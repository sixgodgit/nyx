"""Replay Conduit call saves through real Hermes memory workers in a disposable home."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


def run(root):
    hermes = Path(os.environ["HERMES_AGENT_SRC"]).resolve()
    conduit = Path(os.environ["CONDUIT_NOTIFIER_SRC"]).resolve()
    sys.path.insert(1, str(hermes))
    home, data = root/"hermes", root/"memory"
    home.mkdir()
    for key in list(os.environ):
        if key.startswith(("NYX_", "HERMES_", "EMBEDDING_")) or key.endswith("_API_KEY"):
            del os.environ[key]
    # Keep Hermes' scratch directory and Nyx's temporary-store guard aligned.
    os.environ.update(HOME=str(root), TMPDIR=str(root), HERMES_HOME=str(home), NEXSANDBASE_HOME=str(data),
                      XDG_CONFIG_HOME=str(root/"config"), NYX_EMBED="off", NYX_RERANK="off",
                      NYX_AUTO_PURGE="off", NYX_L3_LLM="off", NYX_VAULT="off", NYX_LANG="en")
    (home/"nyx.json").write_text(json.dumps({"data_dir": str(data), "semantic": "off",
                                             "auto_purge": "off"}), encoding="utf-8")
    (home/"config.yaml").write_text("memory:\n  provider: nyx\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("nyx_real_archive_api", conduit/"dashboard/plugin_api.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    from nexsandglass import history_import
    from nexsandglass.runtime import StoreContext, forget
    from nexsandglass.core import memid, voice_archive
    from nexsandglass.core.memory_provider import NexSandglassProvider

    calls = api.voice_calls
    assert api.memory._configured_memory_provider(api.memory._hermes_memory_config()) == "nyx"
    db = calls._open_voice_db()
    try:
        db.ensure_session("synthetic-chat", source="desktop")
    finally:
        db.close()

    # Capture only the queue boundary. Each delivery uses a fresh provider,
    # Hermes sync_all, its background worker and the notifier's real flush.
    pending = []

    def enqueue(sid, engine, messages, chat_call=False):
        pending.append((sid, messages, not chat_call))

    def save(call_id, turns, *, previous=0, **extra):
        body = dict(call_id=call_id, engine="gpt-live", turns=turns, **extra)
        assert calls.save_voice_turns(body, enqueue)["appended"] == len(turns) - previous
        assert calls.save_voice_turns(body, enqueue)["skipped"] == len(turns)
        assert len(pending) == 1
        return pending.pop()

    store = StoreContext(str(data))

    def snapshot():
        with store.bind():
            return Path(memid._journal_path()).read_bytes(), list(memid.iter_all(include_deleted=True))

    def status(payload):
        with store.bind():
            return voice_archive.reconcile(payload[1])

    turns = [{"role": "user", "text": "我把备用钥匙放在蓝色抽屉里了。", "index": 0},
             {"role": "user", "text": "I painted the drawer myself.", "index": 1},
             {"role": "assistant", "text": "I will remember where you left the spare key.", "index": 2}]
    quote = "\n".join(t["text"] for t in turns[:2])
    checks = {}
    try:
        first = save("standalone-1", turns)
        assert first[2]
        deliver = calls._commit_voice_call_memory
        deliver(*first)
        journal, rows = snapshot()
        checks["joined_fragments"] = ([(r["sender"], r["text"]) for r in rows] ==
                                      [("user", quote), ("agent", turns[2]["text"])]
                                      and journal.count(quote.encode()) == 1 and status(first)["recorded"] == 3)
        deliver(*first)
        checks["repeat_delivery"] = snapshot() == (journal, rows)

        # No complete exchange. Even a fresh provider with zero syncs must
        # treat on_session_end as reconciliation only, including retries.
        partial = save("interrupted-2", turns[:1])
        deliver(*partial)
        deliver(*partial)
        checks["repeat_end_without_sync"] = snapshot() == (journal, rows) and status(partial)["missing"] == 1

        attached = save("attached-3", turns, chat_id="synthetic-chat")
        assert attached[0] == "synthetic-chat" and not attached[2]
        deliver(*attached)
        both = snapshot()
        checks["same_text_distinct_call"] = (both[0].count(quote.encode()) == 2 and len(both[1]) == 4
                                             and status(attached)["recorded"] == 3)
        deliver(*attached)
        checks["repeat_attached_call"] = snapshot() == both

        # A resumed call resends its earlier transcript with two fresh
        # exchanges. The short acknowledgement is deliberately filtered.
        resumed = turns + [
            {"role": "user", "text": "The drawer is in the study.", "index": 3},
            {"role": "assistant", "text": "好的", "index": 4},
            {"role": "user", "text": "I also keep maps there.", "index": 5},
            {"role": "assistant", "text": "The maps are in the study drawer too.", "index": 6}]
        later = save("standalone-1", resumed, previous=len(turns), session_id=first[0])
        deliver(*later)
        after = snapshot()
        deliver(*later)
        checks["resumed_multiple_exchanges"] = (
            after == snapshot() and len(after[1]) == 7
            and status(later) == dict(recorded=3, filtered=1, forgotten=0, missing=0, review=0))

        target = rows[0]["mem_id"]
        with store.bind():
            assert forget({"mem_id": target})["ok"]
        forgotten = snapshot()
        deliver(*first)
        with store.bind():
            assert memid.get(target) is None
        checks["forget_survives_replay"] = (snapshot() == forgotten and status(first)["forgotten"] == 2
                                            and status(attached)["recorded"] == 3)
        history = history_import.HermesDB(str(home/"state.db"))
        try:
            session = next(s for s in history.sessions() if s["id"] == first[0])
            saved = history_import.session_turns(history, session)
            with store.bind():
                imported = history_import.write_turns(history, history_import._provider(), saved)
            checks["real_history_after_forget"] = (
                imported == {"turns": 0, "skipped_dupes": len(resumed)} and snapshot() == forgotten)
        finally:
            history.conn.close()
        # MemoryManager logs initialization errors, but may still send the
        # exchange and session end to the pre-initialization provider.
        failed = save("broken-bind", turns)
        with patch.object(NexSandglassProvider, "_load_settings", side_effect=RuntimeError("test")) as load:
            deliver(*failed)
        checks["failed_init_no_write"] = load.called and snapshot() == forgotten and status(failed)["missing"] == 3
        return {"passed": all(checks.values()), "checks": checks,
                "hermes_commit": subprocess.check_output(["git", "-C", str(hermes), "rev-parse", "HEAD"], text=True).strip(),
                "conduit_commit": subprocess.check_output(["git", "-C", str(conduit), "rev-parse", "HEAD"], text=True).strip(),
                "conduit_modified": bool(subprocess.check_output(["git", "-C", str(conduit), "status", "--porcelain"])),
                "limits": ["Synthetic saved calls with synchronous queue replay. No audio, Dashboard login or model."]}
    finally:
        memid.close_store_connections()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nyx-voice-archive-") as directory:
        report = run(Path(directory))
    args.json.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(report))
    raise SystemExit(0 if report["passed"] else 1)
