"""Real Nyx provider and optional bounded Conduit HTTP, in disposable homes."""
from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


def replay_coordinator(root, client, route):
    """Drive the upstream Swift coordinator against the in-process HTTP route."""
    app = Path(os.environ["CONDUIT_APP_SRC"])
    src = app / "Conduit/Voice/GPTLive"
    exe = root / "voice-replay"
    protocol = src / "GPTLiveProtocol.swift"
    sources = [protocol, src / "GPTLiveMemoryCoordinator.swift", Path(__file__).with_name("voice_coordinator.swift")]
    if "LiveDelegationAdmission.tailWindow" in protocol.read_text(encoding="utf-8"):
        # Newer encoders share a constant with the Apple-only delegation
        # stack. Import just its literal declaration for this Linux replay.
        # Neither the coordinator nor its wire encoder is rewritten.
        shared = app / "Shared/WatchVoice/WatchBridgeDelegation.swift"
        admission = shared.read_text(encoding="utf-8").split("struct LiveDelegationAdmission {", 1)[1].split("\n}", 1)[0]
        declaration = re.search(r"(?m)^ +static let tailWindow: TimeInterval = \d+(?:\.\d+)? *$", admission)
        assert declaration, "Conduit changed the delegation time window declaration"
        support = root / "DelegationWindow.swift"
        support.write_text("import Foundation\nenum LiveDelegationAdmission {\n" + declaration[0] + "\n}\n", encoding="utf-8")
        sources.append(support)
    build = subprocess.run(["swiftc", "-swift-version", "6", "-parse-as-library", "-module-cache-path",
                            root / "modules", *sources, "-o", exe], capture_output=True, text=True, timeout=60)
    assert build.returncode == 0, build.stderr[:2000]
    turns = []
    with subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as replay:
        try:
            for line in replay.stdout:
                body = json.loads(line)
                if body.get("done"):
                    break
                assert len(turns) < 7
                turns.append(body["voice_turn"])
                response = client.post(route, json=body)
                assert response.status_code == 200 and response.json()["ok"]
                replay.stdin.write(json.dumps({"results": response.json()["results"]}) + "\n")
                replay.stdin.flush()
            else:
                raise AssertionError("Swift replay ended without completing")
            assert replay.wait(timeout=5) == 0
        finally:
            if replay.poll() is None:
                replay.kill()
    assert len(turns) == 7
    first, second = turns[0]["call_id"], turns[3]["call_id"]
    assert first != second and [t["call_id"] for t in turns] == [first]*3 + [second]*4
    assert [t["revision"] for t in turns] == [1, 2, 3, 1, 2, 3, 4]
    assert [t.get("previous_revision") for t in turns] == [None, 1, 2, None, None, None, None]
    return subprocess.check_output(["git", "-C", str(app), "rev-parse", "HEAD"], text=True).strip()


def run(root):
    home, data = root/"hermes", root/"memory"
    home.mkdir()
    os.environ.update(HERMES_HOME=str(home), NEXSANDBASE_HOME=str(data),
                      XDG_CONFIG_HOME=str(root/"config"), NYX_EMBED="off", NYX_RERANK="off",
                      NYX_AUTO_PURGE="off", NYX_L3_LLM="off", NYX_LANG="en")
    for key in ("NYX_ALLOW_PROD_DB", "NYX_OWNER_IDS", "NYX_NOW", "NYX_RESPONSE_LANGUAGE",
                "NYX_EMBED_PROVIDER", "NYX_EMBED_MODEL", "EMBEDDING_API_URL", "EMBEDDING_API_KEY",
                "NYX_UNDERSTAND_LLM", "WTHREAD_LLM_EXTRACTION", "NYX_CONTEXT_TOKENS",
                "NYX_BUNDLE_MAX_TOKENS", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY"):
        os.environ.pop(key, None)
    hermes, conduit = Path(os.environ["HERMES_AGENT_SRC"]), Path(os.environ["CONDUIT_NOTIFIER_SRC"])
    sys.path.insert(1, str(hermes))
    (home/"nyx.json").write_text(json.dumps({"data_dir": str(data), "semantic": "off", "auto_purge": "off",
                                          "context_tokens": 2400}), encoding="utf-8")
    (home/"config.yaml").write_text("memory:\n  provider: nyx\n", encoding="utf-8")
    from nexsandglass.runtime import StoreContext, observe, forget, restore
    from nexsandglass.core import memid, provenance
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    store, other = StoreContext(str(data)), StoreContext(str(root/"other-memory"))
    quote = "我对花生过敏，\n但是花生油还没有确认。"
    external = "Cobalt capsule report is unverified."
    query = "Am I allergic to peanuts?"
    with store.bind():
        assert observe(quote, source="user", force_promote=True).ok
        target = next(row["mem_id"] for row in memid.iter_all() if row["text"] == quote)
        assert observe(external, source="tool", force_promote=True).ok
        external_id = next(row["mem_id"] for row in memid.iter_all() if row["text"] == external)
        journal = Path(memid._journal_path())
        original = journal.read_bytes()
    with other.bind():
        assert observe("PRIVATE_BOUNDED_PROFILE_CANARY_2846", source="user", force_promote=True).ok
    spec = importlib.util.spec_from_file_location("nyx_real_bounded_voice_api", conduit/"dashboard/plugin_api.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    # Configuration/file reads alone are fixtures. Discovery, provider,
    # profile execution, storage, locks and HTTP handlers are actual sources.
    api.memory._hermes_memory_config = lambda: {"memory": {"provider": "nyx"}}
    api.memory._hermes_builtin_memory = lambda config: ""
    api.memory._memory_provider_init_kwargs = lambda: {
        "platform": "conduit_voice", "hermes_home": str(home), "agent_context": "primary"}
    api.memory._memory_providers = api.memory._MemoryProviders()
    app = FastAPI()
    app.include_router(api.router, prefix="/api/plugins/conduit_push")
    route = "/api/plugins/conduit_push/memory/recall"
    checks = {}
    coordinator = {}
    try:
        with TestClient(app) as client:
            def read(cap=450, timeout=750, text=query):
                return client.post(route, json={"query": text, "max_utf8_bytes": cap, "timeout_ms": timeout})
            first = read()
            provider = next(iter(api.memory._memory_providers._entries.values())).provider
            trace = provider.context_trace("conduit_voice_recall")
            checks["real_provider_source"] = Path(inspect.getfile(type(provider))).resolve().is_relative_to(REPO)
            checks["bounded_original_multiline"] = (first.status_code == 200 and first.json().get("available") is True
                and quote in first.json().get("results", "") and len(first.json()["results"].encode("utf-8")) <= 450)
            checks["canonical_trace"] = target in trace["evidence_ids"] and trace["sent"] is None and trace["applied"] is None
            tiny = read(cap=1)
            checks["tiny_budget_omits_whole_source"] = tiny.status_code == 200 and not tiny.json().get("results")
            legacy = client.post(route, json={"query": query})
            checks["legacy_request_retained"] = legacy.status_code == 200 and quote in legacy.json().get("results", "")
            external_read = read(text="cobalt capsule report")
            external_trace = provider.context_trace("conduit_voice_recall")
            checks["external_source_is_not_upgraded"] = (external_read.status_code == 200
                and external in external_read.json().get("results", "")
                and "unverified" in external_read.json()["results"]
                and "source: tool" in external_read.json()["results"]
                and external_id in external_trace["evidence_ids"])
            # Fault injection changes the actual source trust, rather than a
            # fake retrieval result, and the next HTTP read must revalidate it.
            with store.bind():
                conn = memid.get_conn()
                conn.execute("UPDATE provenance SET signal=? WHERE mem_id=?", (provenance.TAINTED, external_id))
                conn.commit()
            tainted = read(text="cobalt capsule report")
            checks["tainted_source_is_not_recalled"] = tainted.status_code == 200 and external not in tainted.json().get("results", "")
            with other.bind():
                isolated = read(text="PRIVATE_BOUNDED_PROFILE_CANARY_2846")
            checks["ambient_profile_cannot_change_store"] = (isolated.status_code == 200
                and "PRIVATE_BOUNDED_PROFILE_CANARY_2846" not in isolated.json().get("results", ""))
            with provider._lock:
                started = time.monotonic()
                expired = read(timeout=100)
                elapsed = time.monotonic()-started
                checks["short_lock_wait_has_no_late_facts"] = (elapsed < 2 and expired.status_code in (200, 504)
                    and not expired.json().get("results"))
            recovered = read()
            checks["short_wait_does_not_poison_provider"] = recovered.status_code == 200 and quote in recovered.json().get("results", "")
            with store.bind():
                checks["reads_do_not_rewrite_journal"] = journal.read_bytes() == original
                assert forget({"mem_id": target})["ok"]
            hidden = read()
            checks["forget_invalidates_bounded_read"] = hidden.status_code == 200 and quote not in hidden.json().get("results", "")
            with store.bind():
                assert restore(target)["ok"]
            restored = read()
            checks["restore_recalls_original"] = restored.status_code == 200 and quote in restored.json().get("results", "")
            with store.bind():
                checks["byte_exact_roundtrip_and_same_id"] = journal.read_bytes() == original and memid.get(target)["text"] == quote
            # A notifier that understands the scoped protocol forwards the exact wire fields.
            if hasattr(api.memory, "_voice_turn"):
                from uuid import uuid4
                call, other_call = str(uuid4()), str(uuid4())
                def turn_read(call_id, rev, text, previous=None, **extra):
                    turn = {"call_id": call_id, "turn_id": str(uuid4()), "revision": rev, **extra}
                    if previous is not None:
                        turn["previous_revision"] = previous
                    return client.post(route, json={"query": text, "max_utf8_bytes": 450,
                                                   "timeout_ms": 750, "voice_turn": turn})
                def result(response):
                    assert response.status_code == 200, response.text
                    return response.json()["results"]
                checks["scoped_first_turn"] = quote in result(turn_read(call, 1, "我对花生过敏吗？"))
                first_request_id = provider.context_trace("conduit_voice_recall")["request_id"]
                checks["other_call_cannot_resume"] = not result(turn_read(other_call, 2, "What was that again?", 1))
                before = provider.context_trace("conduit_voice_recall", request_id=first_request_id)
                checks["whole_scoped_followup"] = quote in result(turn_read(call, 2, "What was that again?", 1))
                after = provider.context_trace("conduit_voice_recall", request_id=first_request_id)
                checks["previous_revision_only_confirms_queue"] = (
                    before["queued"] is None and after["queued"] is True
                    and after["request_id"] == first_request_id and after["revision"] == 1
                    and all(after[key] is None for key in ("sent", "applied", "model_used")))
                checks["late_revision_discarded"] = not result(turn_read(call, 1, query))
                checks["next_explicit_turn"] = quote in result(turn_read(call, 3, query))
                checks["unqueued_result_not_reused"] = not result(turn_read(call, 4, "What was that again?"))
                checks["focus_before_forget"] = quote in result(turn_read(call, 5, query))
                with store.bind():
                    assert forget({"mem_id": target})["ok"]
                checks["forgotten_focus_not_reused"] = not result(turn_read(call, 6, "What was that again?", 5))
                with store.bind():
                    assert restore(target)["ok"]
                checks["malformed_turn_is_rejected"] = turn_read(call, True, query).status_code == 400
            if os.environ.get("CONDUIT_APP_SRC"):
                commit = replay_coordinator(root, client, route)
                checks["swift_call_reconnect_timeout_and_followup"] = True
                coordinator = dict(app_commit=commit, simulated_turns=7, simulated_queue_acceptances=3,
                                   model_use=None, delivery_ack=None)
        return {"passed": all(checks.values()), "checks": checks, "coordinator": coordinator,
                "hermes_commit": subprocess.check_output(["git", "-C", str(hermes), "rev-parse", "HEAD"], text=True).strip(),
                "conduit_commit": subprocess.check_output(["git", "-C", str(conduit), "rev-parse", "HEAD"], text=True).strip(),
                "limits": ["in-process HTTP and disposable configuration; no dashboard login or audio",
                           "bounded waiter and expired output; arbitrary provider I/O remains cooperative"]}
    finally:
        api.memory._memory_providers.clear()
        memid.close_store_connections()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="nyx-voice-budget-") as folder:
            report = run(Path(folder))
    except Exception as error:
        report = {"passed": False, "error": type(error).__name__, "detail": str(error)[:500]}
    args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
