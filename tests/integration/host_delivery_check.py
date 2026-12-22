"""Replay synthetic Hermes request/response events against a disposable Nyx profile."""
from __future__ import annotations

import argparse
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[2]


def run(root):
    hermes = Path(os.environ["HERMES_AGENT_SRC"]).resolve()
    sys.path[:0] = [str(REPO), str(hermes)]
    home, data = root / "hermes", root / "memory"
    for key in list(os.environ):
        if key.startswith(("NYX_", "HERMES_", "EMBEDDING_")) or key.endswith("_API_KEY"):
            del os.environ[key]
    os.environ.update(HOME=str(root), HERMES_HOME=str(home), NEXSANDBASE_HOME=str(data),
                      XDG_CONFIG_HOME=str(root / "config"), TMPDIR=str(root), NYX_LANG="en",
                      NYX_EMBED="off", NYX_RERANK="off", NYX_AUTO_PURGE="off", NYX_VAULT="off",
                      NYX_L3_LLM="off", NYX_NOW="2026-10-02 12:00:00", NYX_TIMEZONE="UTC")
    plugin = home / "plugins" / "nyx"
    shutil.copytree(REPO / "hermes-plugin", plugin)
    (home / "config.yaml").write_text("memory:\n  provider: nyx\n", encoding="utf-8")
    (home / "nyx.json").write_text(json.dumps({"data_dir": str(data)}), encoding="utf-8")

    from plugins import memory
    from agent.memory_manager import MemoryManager
    from agent.turn_context import compose_user_api_content
    from hermes_cli.lifecycle import invoke_hook

    session = "synthetic-chat"
    fact = "我的备用铜钥匙放在玄关的青瓷碗里。"
    question = "我提过备用铜钥匙吗？"
    event = "I have my driving test tomorrow morning."
    channels = ("hermes_system", "hermes_prefetch")
    managers = []

    def load():
        provider = memory.load_memory_provider("nyx")
        manager = MemoryManager()
        managers.append(manager)
        manager.add_provider(provider)
        manager.initialize_all(session, platform="cli", agent_context="primary", hermes_home=str(home))
        assert manager.get_provider("nyx") is provider
        return manager, provider

    def request(number, sid=session, turn="turn-1"):
        return dict(session_id=sid, turn_id=turn, api_request_id=f"{turn}:api:{number}",
                    started_at=time.time(), api_call_count=number, platform="cli")

    def pre(attempt, prompt, messages):
        invoke_hook("pre_api_request", **attempt, system_prompt=prompt,
                    request_messages=messages, user_message=question)

    def post(attempt):
        invoke_hook("post_api_request", **attempt, finish_reason="stop", assistant_content_chars=8)

    def unconfirmed(provider):
        for name in channels:
            trace = provider.context_trace(name)
            if trace["sent"] is True or trace["applied"] is True or trace.get("model_used") is not None:
                return False
        return True

    checks = {}
    try:
        manager, provider = load()
        checks["host_discovery"] = (
            memory.find_provider_dir("nyx") == plugin
            and all(Path(inspect.getfile(fn)).resolve().is_relative_to(hermes)
                    for fn in (MemoryManager, invoke_hook, compose_user_api_content))
        )
        from nexsandglass.core import followups
        for line in (event, fact):
            manager.sync_all(line, "", session_id=session)
        assert manager.flush_pending(timeout=30)
        followups.refresh()
        system = manager.build_system_prompt()
        manager.on_turn_start(1, question)
        recall = manager.prefetch_all(question, session_id=session)
        checks["generated_both"] = event in system and fact in recall and unconfirmed(provider)
        assert checks["generated_both"]
        journal = data / "sandglass.txt"
        before = journal.read_bytes()
        wire = compose_user_api_content(question, recall, "")
        user = {"role": "user", "content": wire}
        prompt = "Synthetic Hermes instructions.\n\n" + system

        post(request(1))
        checks["unsolicited_response"] = unconfirmed(provider)
        foreign = request(2, "another-session")
        pre(foreign, prompt, [user])
        post(foreign)
        checks["other_session"] = unconfirmed(provider)
        invalid = (
            ("modified", prompt.replace("driving test", "meeting"),
             [dict(user, content=wire.replace("青瓷碗", "抽屉"))]),
            ("missing", "", [dict(user, content=question)]),
            ("wrong_role", "", [dict(user, role="assistant")]),
            ("history_only", "", [user, {"role": "assistant", "content": "OK"},
                                  dict(user, content=question)]),
        )
        for n, (case, candidate, messages) in enumerate(invalid, 3):
            attempt = request(n)
            pre(attempt, candidate, messages)
            post(attempt)
            checks[case] = unconfirmed(provider)

        failed = request(7)
        pre(failed, prompt, [user])
        invoke_hook("api_request_error", **failed)
        post(failed)
        checks["failed_attempt"] = unconfirmed(provider)
        # Hermes reuses both api_request_id and started_at on retries.
        # Only the last payload can be matched against the response.
        retry = request(8)
        pre(retry, prompt, [user])
        pre(dict(retry, retry_count=1), "", [dict(user, content=question)])
        post(retry)
        checks["retry_without_context"] = unconfirmed(provider)
        prompt = "Synthetic Hermes instructions.\n\n" + manager.build_system_prompt()
        checks["no_early_cooldown"] = event in prompt
        success = request(9)
        pre(success, prompt, [user])
        checks["pre_only"] = unconfirmed(provider)
        post(dict(success, api_request_id="unrelated"))
        checks["unrelated_response"] = unconfirmed(provider)
        post(success)
        for channel in channels:
            trace = provider.context_trace(channel)
            checks[channel] = (trace["sent"] is True and trace["applied"] is True
                               and trace["model_used"] is None)
        checks["trace_content_free"] = all(s not in repr(provider.context_trace())
                                            for s in (event, fact, question, prompt))
        checks["cooldown_after_response"] = (event not in manager.build_system_prompt()
                                             and any(event in c["text"] for c in followups.current()))

        # A second discovery may replace the first set of plugin callbacks.
        # Neither live provider may claim an ambiguous session's response.
        other_manager, other = load()
        recalls = []
        for mgr in (manager, other_manager):
            mgr.on_turn_start(2, question)
            recalls.append(mgr.prefetch_all(question, session_id=session))
        assert fact in recalls[0] and recalls[0] == recalls[1]
        repeated = dict(user, content=compose_user_api_content(question, recalls[0], ""))
        ambiguous = request(1, turn="turn-2")
        pre(ambiguous, "", [repeated])
        post(ambiguous)
        checks["ambiguous_session"] = all(
            p.context_trace("hermes_prefetch")["sent"] is not True for p in (provider, other))
        # Unloading the second provider must not lose hooks for the first.
        managers.pop().shutdown_all()
        unique = request(2, turn="turn-2")
        pre(unique, "", [repeated])
        post(unique)
        checks["surviving_provider"] = provider.context_trace("hermes_prefetch")["applied"] is True
        checks["journal_unchanged"] = before == journal.read_bytes()
        return dict(passed=all(checks.values()), checks=checks,
                    hermes_commit=subprocess.check_output(
                        ["git", "-C", str(hermes), "rev-parse", "HEAD"], text=True).strip(),
                    limits=["Real Hermes dispatch with synthetic requests and responses. No API, model or audio."])
    finally:
        for manager in reversed(managers):
            manager.shutdown_all()
        if managers:
            from nexsandglass.core import memid
            memid.close_store_connections()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nyx-host-delivery-") as directory:
        report = run(Path(directory))
    args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))
    raise SystemExit(0 if report["passed"] else 1)
