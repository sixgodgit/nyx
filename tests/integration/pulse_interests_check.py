"""Run directly with HERMES_AGENT_SRC and a compatible CONDUIT_NOTIFIER_SRC.

A disposable Hermes profile, real provider discovery and report gathering.
The candidate model is a recording stub. No scheduled jobs or deliveries.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import types
from datetime import datetime, timezone


def run(root):
    repo = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(repo), os.environ["HERMES_AGENT_SRC"]]
    notifier = types.ModuleType("test_notifier")
    notifier.__path__ = [os.environ["CONDUIT_NOTIFIER_SRC"]]
    sys.modules[notifier.__name__] = notifier
    home, data = root / "hermes", root / "nyx"
    os.environ.clear()
    os.environ.update(HOME=str(root), HERMES_HOME=str(home), NEXSANDBASE_HOME=str(data),
                      XDG_CONFIG_HOME=str(root / "config"), NYX_EMBED="off", NYX_RERANK="off",
                      NYX_AUTO_PURGE="off", NYX_VAULT="off", NYX_L3_LLM="off", NYX_TIMEZONE="UTC")
    shutil.copytree(repo / "hermes-plugin", home / "plugins" / "nyx")
    config = home / "config.yaml"
    config.write_text("memory:\n  provider: nyx\n  pulse_topics: [具身智能, robotics]\n", encoding="utf-8")
    (home / "nyx.json").write_text(json.dumps({"data_dir": str(data)}))

    from plugins.memory import load_memory_provider
    from test_notifier import pulse_candidates, pulse_learning, pulse_report, pulse_store
    from nexsandglass.core import clock, memid

    clock.set_global("2026-10-12 12:00:00")
    now = datetime(2026, 10, 12, 12, tzinfo=timezone.utc).timestamp()
    writer = load_memory_provider("nyx")
    writer.initialize("history", hermes_home=str(home), agent_context="primary")
    if writer._warm_thread:
        writer._warm_thread.join(5)
        assert not writer._warm_thread.is_alive()
    past = "我对具身智能特别感兴趣。"
    with clock.frozen("2026-10-01 10:00:00"):
        writer.sync_turn(past, "好的。", session_id="history")
    writer.shutdown()

    # Small subset of state.db consumed by Pulse's read-only recent chat query.
    db = sqlite3.connect(home / "state.db")
    db.executescript("""
        CREATE TABLE sessions(id TEXT PRIMARY KEY, source TEXT, session_key TEXT,
            parent_session_id TEXT, started_at REAL, last_activity_at REAL,
            title TEXT, archived INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0,
            pinned INTEGER DEFAULT 0, model TEXT, model_config TEXT);
        CREATE TABLE messages(id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT,
            timestamp REAL, active INTEGER DEFAULT 1, compacted INTEGER DEFAULT 0, display_kind TEXT,
            display_metadata TEXT);
        INSERT INTO sessions(id, source, title, started_at) VALUES ('news', 'desktop', 'News', 1000);
    """)
    recent = "具身智能实验室开放参观了，报名截止日期是 2026-10-14。"
    db.execute("INSERT INTO messages(session_id, role, content, timestamp) VALUES ('news','user',?,?)",
               (recent, now - 60))
    db.commit()
    db.close()

    store = pulse_store.PulseStore(home / "pulse.db")
    for key, value in (("enabled", True), ("memory", True), ("report_profiles", "this"), ("time_zone", "UTC")):
        store.set(key, value)

    def report():
        return pulse_report.gather(home, store, home_chat_id="pulse", now=now,
                                   room=pulse_candidates.CONTEXT_BUDGET, keyed=True,
                                   ratings=False, next_steps=True, interests=True)

    prompts = []

    def model(instructions, text, **kwargs):
        prompts.append(text)
        return {"found": []}, 0

    result, _ = pulse_candidates.ask(model, report(), nudge="balanced")
    assert not result and len(prompts) == 1
    assert recent in prompts[0] and past not in prompts[0]
    assert prompts[0].count("2026-10-01") == 1 and "robotics" not in prompts[0]
    # A provider date is not a candidate. Exercise candidate parsing and
    # selection separately with a fixed duplicate reply, then a muted chat.
    from nexsandglass.pulse_outcomes import score
    from nexsandglass.runtime import StoreContext
    pick = dict(kind="interest", asked=False, bring_up=True, value=4, skip="", actionable=True,
                line="实验室开放参观，报名截止 2026-10-14", why="报名还剩两天。", source="chat",
                chat="c1", area="work", shape="due", due="2026-10-14", facts={"due": "2026-10-14"},
                actions=[dict(does="ask", label="查看详情", say="如何报名？")])

    decisions = []

    def duplicate_reply(instructions, text, **kwargs):
        assert text.count("2026-10-01") == 1 and recent in text and past not in text
        return {"found": [pick, pick]}, 0

    def choose():
        gathered = report()
        rows, _ = pulse_candidates.ask(duplicate_reply, gathered, nudge="balanced")
        decisions.append(dict(report_id=f"run-{len(decisions)}", hint="2026-10-01" in gathered.text,
                              candidate=any(row["kind"] == "interest" for row in rows), shown=None,
                              helpful=None, disruptive=None))
        pulse_candidates.decide(store, rows, now=now, zone=timezone.utc)
        assert any(row["skip"] == "raised" for row in rows)
        return pulse_candidates.picks(rows)

    [chosen] = choose()
    assert chosen["chat_id"] == "news" and chosen["kind"] == "interest"
    store.add_lesson(dict(kind=pulse_store.NOTICED, what=pulse_learning.RULE, value="News", profile="",
                          chat_id="news", cause="not relevant", created_at=now - 120))
    assert not choose()
    metrics = score(decisions)["with_hint"]
    assert metrics["candidate"]["yes"] == 2 and metrics["shown"]["unknown"] == 2
    assert metrics["helpful"]["rate"] is None and metrics["disruptive"]["rate"] is None

    (data / "recording_paused.json").write_text("{}")
    assert "2026-10-01" not in report().text
    (data / "recording_paused.json").unlink()
    store.set("report_profiles", "all")
    assert "2026-10-01" not in report().text
    store.set("report_profiles", "this")
    assert "2026-10-01" in report().text
    config.write_text("memory:\n  provider: nyx\n")
    assert "2026-10-01" not in report().text
    config.write_text("memory:\n  provider: nyx\n  pulse_topics: [具身智能]\n", encoding="utf-8")
    with StoreContext(str(data)).bind():
        memid.allocate("我对具身智能失去了兴趣。", sender="user", ts="2026-10-12 08:00:00")
        memid.allocate(past, sender="user", ts="2026-10-02 08:00:00")
    assert "## Earlier interest" not in report().text
    memid.close_store_connections()
    print("Pulse replay passed. Silence, deduplication, muting and late import checked. No delivery.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="nyx-pulse-") as directory:
        run(Path(directory))
