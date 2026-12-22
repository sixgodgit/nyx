"""M2-05. Only an explicit host confirmation cools a proactive follow-up."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import sqlite3
import threading

import pytest

from nexsandglass.core import clock, followups, memid, settings
from nexsandglass.runtime import StoreContext


START = datetime(2026, 3, 1, 10)
PLAN = "我明天有腾讯的面试。"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("NYX_FOLLOWUP_COOLDOWN_HOURS", raising=False)
    monkeypatch.delenv("NYX_FOLLOW_UPS", raising=False)
    bound = StoreContext(str(tmp_path / "store"))
    with bound.bind(), clock.frozen(START):
        yield bound
    memid.close_store_connections()


def _write(text=PLAN, when=START - timedelta(hours=1)):
    with clock.frozen(when):
        mid = memid.allocate(text, sender="user")
        followups.refresh()
    return mid


def _pending():
    return tuple((item["mem_id"], item["event_key"]) for item in followups.due(proactive=True))


def _history():
    return memid.get_conn().execute("SELECT event_key, applied_at FROM followup_cooldowns").fetchall()


def test_preview_never_consumes_and_only_proactive_prompts_cool(store):
    mid = _write()
    first = _pending()
    assert first[0][0] == mid and PLAN in followups.render()
    assert _pending() == first
    assert not memid.get_conn().execute(
        "SELECT 1 FROM sqlite_master WHERE name='followup_cooldowns'").fetchone()
    assert followups.record_applied(first * 2) == 1
    memid.close_store_connections()
    assert not _pending() and not followups.render()
    assert followups.current()[0]["mem_id"] == mid
    assert "event_key" not in followups.due()[0]
    rows = _history()
    assert len(rows) == 1 and rows[0][0] == first[0][1]
    assert len(rows[0][0]) == 64 and type(rows[0][1]) is float
    assert "腾讯" not in repr(rows) and mid not in repr(rows)
    with clock.frozen(START + timedelta(hours=24, microseconds=-1)):
        assert followups.record_applied(first) == 0
        assert _history() == rows and not _pending()
    with clock.frozen(START + timedelta(hours=24)):
        assert _pending() == first


def test_independent_events_in_one_source_do_not_echo_the_cooling_sentence(store):
    mid = _write(PLAN + "我后天有考试。")
    first, second = _pending()
    assert first[0] == second[0] == mid and first[1] != second[1]
    assert followups.record_applied((first,)) == 1
    assert _pending() == (second,)
    assert "考试" in followups.render() and "面试" not in followups.render()


def test_shared_sentence_stays_indivisible(store):
    _write("I have an interview and a dentist appointment tomorrow.")
    first, second = _pending()
    assert first[0] == second[0] and first[1] != second[1]
    assert followups.record_applied((first,)) == 1
    assert not followups.render()


def test_alias_respects_cooldown_but_changed_organization_or_date_does_not(store):
    _write()
    assert followups.record_applied(_pending()) == 1
    with clock.frozen(START + timedelta(minutes=5)):
        later = _write("I have a Tencent interview tomorrow.", START + timedelta(minutes=1))
        assert followups.due()[0]["mem_id"] == later and not _pending()
        other = _write("I have a Google interview tomorrow.", START + timedelta(minutes=2))
        new_date = _write("后天有腾讯的面试。", START + timedelta(minutes=3))
        assert {mid for mid, _ in _pending()} == {other, new_date}


def test_only_current_eligible_pairs_can_start_cooldown(store):
    mid = _write()
    pair, = _pending()
    assert followups.record_applied((("invalid", pair[1]), (mid, "invalid"))) == 0
    assert _pending() == (pair,)
    followups.switch(False)
    assert not _pending() and followups.record_applied((pair,)) == 0
    assert followups.current()[0]["mem_id"] == mid
    followups.switch(True)
    _write("腾讯的面试取消了。", START)
    assert not _pending() and followups.record_applied((pair,)) == 0


@pytest.mark.parametrize("reason", ["forgotten", "tainted", "edited"])
def test_late_confirmation_does_not_cool_changed_or_inactive_sources(store, reason):
    mid = _write()
    pairs = _pending()
    with memid.get_conn() as db:
        if reason == "forgotten":
            db.execute("UPDATE memories SET deleted_at='2026-03-01' WHERE mem_id=?", (mid,))
        elif reason == "tainted":
            db.execute("UPDATE provenance SET signal='tainted' WHERE mem_id=?", (mid,))
        else:
            db.execute("UPDATE memories SET text='我明天有微软的面试。' WHERE mem_id=?", (mid,))
    assert followups.record_applied(pairs) == 0
    assert not db.in_transaction


def test_settings_are_bounded_and_store_scoped(store, tmp_path, monkeypatch):
    mid = _write()
    pair, = _pending()
    with settings.scope({"NYX_FOLLOWUP_COOLDOWN_HOURS": "0"}):
        assert followups.record_applied((pair,)) == 0
    assert followups.record_applied((pair,)) == 1
    with StoreContext(str(tmp_path / "other")).bind():
        assert _write() == mid
        assert _pending() == (pair,)
    assert not _pending()
    for raw in ("-1", "169", "99 days", "x" * 9999, "0.5"):
        with settings.scope({"NYX_FOLLOWUP_COOLDOWN_HOURS": raw}):
            assert followups._cooldown_hours() == 24
    with settings.scope({"NYX_FOLLOWUP_COOLDOWN_HOURS": "2"}):
        with clock.frozen(START + timedelta(hours=2)):
            assert _pending() == (pair,)
            monkeypatch.setenv("NYX_FOLLOWUP_COOLDOWN_HOURS", "168")
            assert not _pending()


def test_concurrent_confirmations_record_only_once(store):
    _write()
    pairs = _pending()
    gate = threading.Barrier(6)

    def confirm(_):
        try:
            with store.bind(), clock.frozen(START):
                gate.wait(timeout=10)
                return followups.record_applied(pairs)
        finally:
            memid.close_store_connections()

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(confirm, range(6))) == 1
    assert len(_history()) == 1


def test_preserves_other_transaction_and_rolls_back_ledger_failure(store):
    _write()
    pairs = _pending()
    db = memid.get_conn()
    db.execute("BEGIN")
    db.execute("INSERT INTO followup_meta(key,value) VALUES ('sentinel','value')")
    with pytest.raises(RuntimeError, match="pending transaction"):
        followups.record_applied(pairs)
    assert _pending() == pairs and db.in_transaction
    db.rollback()
    assert not db.execute("SELECT value FROM followup_meta WHERE key='sentinel'").fetchall()
    db.execute("CREATE TABLE followup_cooldowns(event_key TEXT PRIMARY KEY, applied_at REAL)")
    db.execute("CREATE TRIGGER broken BEFORE INSERT ON followup_cooldowns BEGIN SELECT RAISE(FAIL,'stub'); END")
    with pytest.raises(sqlite3.IntegrityError):
        followups.record_applied(pairs)
    assert not db.in_transaction and not _history()


def test_forget_between_reconciliation_and_commit_is_not_cooled(store, monkeypatch):
    mid = _write()
    pairs = _pending()
    original = followups.due
    changed = False

    def forget_after_read(*args, **kwargs):
        nonlocal changed
        candidates = original(*args, **kwargs)
        if not changed:
            changed = True
            other = sqlite3.connect(store.path("nyx.db"))
            try:
                with other:
                    other.execute("UPDATE memories SET deleted_at='2026-03-01' WHERE mem_id=?", (mid,))
            finally:
                other.close()
        return candidates

    monkeypatch.setattr(followups, "due", forget_after_read)
    assert followups.record_applied(pairs) == 0
    assert changed and not memid.get_conn().in_transaction


def test_new_confirmation_prunes_receipts_outside_maximum_window(store):
    _write()
    old = _pending()
    assert followups.record_applied(old) == 1
    with clock.frozen(START + timedelta(days=8)):
        _write("明天有考试。", START + timedelta(days=8, minutes=-5))
        new = _pending()[0]
        assert followups.record_applied((new,)) == 1
        assert [row[0] for row in _history()] == [new[1]]


def test_busy_writer_skips_cooldown_and_restores_timeout(store):
    _write()
    pairs = _pending()
    db = memid.get_conn()
    before = db.execute("PRAGMA busy_timeout").fetchone()[0]
    other = sqlite3.connect(store.path("nyx.db"))
    try:
        other.execute("BEGIN IMMEDIATE")
        assert followups.record_applied(pairs) == 0
        assert db.execute("PRAGMA busy_timeout").fetchone()[0] == before
    finally:
        other.close()
    assert not db.in_transaction and _pending() == pairs
    assert followups.record_applied(pairs) == 1
