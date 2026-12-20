"""Saved calls share durable fragment receipts, separate from read-only ASR."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nexsandglass import history_import as history
from nexsandglass.core import memid, recording, voice_archive
from nexsandglass.core.memory_provider import NexSandglassProvider
from nexsandglass.runtime import StoreContext
from tests.test_history_import import _SCHEMA

USER = "My spare brass key is in the blue drawer."
REPLY = "The key was last seen in the blue drawer."


def parts(call="call:one", roles=("user", "assistant"), start=0):
    return [{"role": role, "platform_message_id": f"conduit-voice:{call}:{i}"}
            for i, role in enumerate(roles, start)]


def writer():
    p = NexSandglassProvider()
    p._voice_archive_active = True
    p._voice_recall_open = True
    return p


@pytest.fixture
def store(tmp_path, monkeypatch):
    context = StoreContext(str(tmp_path / "synthetic"))
    monkeypatch.setattr(NexSandglassProvider, "_index_semantic", staticmethod(lambda: None))
    with context.bind():
        yield context
    memid.close_store_connections()


def journal():
    path = Path(memid._journal_path())
    return path.read_bytes() if path.exists() else b""


def test_replayed_call_skips_scrub_and_promotion_even_on_new_session(store, monkeypatch):
    from nexsandglass.runtime import orchestrator, promotion
    promote = Mock(return_value=SimpleNamespace(ok=True))
    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: SimpleNamespace(observe=promote))
    monkeypatch.setattr(promotion.PromotionEngine, "observe",
                        lambda *args: SimpleNamespace(disposition="promote"))
    scrub = Mock(wraps=NexSandglassProvider._scrub_turn)
    monkeypatch.setattr(NexSandglassProvider, "_scrub_turn", staticmethod(scrub))
    receipts = parts(roles=("user", "user", "assistant"))
    p = writer()
    p.sync_turn(USER, REPLY, messages=receipts, session_id="a")
    before = journal()
    assert before.count(USER.encode()) == before.count(REPLY.encode()) == 1
    assert promote.call_count == 2 and scrub.call_count == 1
    memid.close_store_connections()
    second = writer()
    second.sync_turn(USER, REPLY, messages=receipts, session_id="b")
    second.sync_turn("a different late correction", REPLY, messages=receipts, session_id="b")
    second.on_session_end([dict(r, content=USER) for r in receipts])
    assert journal() == before and promote.call_count == 2 and scrub.call_count == 1
    assert second.voice_archive_status(receipts)["recorded"] == 3
    rows = memid.get_conn().execute("SELECT * FROM voice_archive_receipts").fetchall()
    assert "call:one" not in repr(rows) and "drawer" not in repr(rows)
    second.sync_turn(USER, REPLY, messages=parts("call:two"))
    assert journal().count(USER.encode()) == 2 and promote.call_count == 4


def test_concurrent_providers_cannot_double_write(store):
    barrier = threading.Barrier(6)
    def submit(_):
        try:
            with store.bind():
                barrier.wait(timeout=10)
                writer().sync_turn(USER, REPLY, messages=parts())
        finally:
            memid.close_store_connections()
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(submit, range(6)))
    assert writer().voice_archive_status(parts())["recorded"] == 2
    assert journal().count(USER.encode()) == journal().count(REPLY.encode()) == 1


@pytest.mark.parametrize("reason", ["paused", "subagent", "missing", "foreign", "duplicate", "bad_role",
                                     "order", "partial", "revision", "oversize", "leading_zero"])
def test_denied_or_malformed_batch_never_reaches_fallback(store, reason, monkeypatch):
    p, rows = writer(), parts()
    if reason == "paused":
        monkeypatch.setattr(recording, "paused", lambda: True)
    elif reason == "subagent":
        p._agent_context = "subagent"
    elif reason == "missing":
        rows = None
    elif reason == "foreign":
        rows[-1] = parts("another")[-1]
    elif reason == "duplicate":
        rows[1]["platform_message_id"] = rows[0]["platform_message_id"]
    elif reason == "bad_role":
        rows[0]["role"] = "system"
    elif reason == "order":
        rows.reverse()
    elif reason == "partial":
        rows[0]["final"] = False
    elif reason == "revision":
        rows[0]["revision"] = 2
    elif reason == "oversize":
        rows = parts(start=100000)
    elif reason == "leading_zero":
        rows[0]["platform_message_id"] = "conduit-voice:call:one:00"
    p.sync_turn(USER, REPLY, messages=rows)
    p.on_session_end([dict(r, content=USER) for r in parts()])
    assert not journal()
    assert p.voice_archive_status(parts())["missing"] == 2


def test_receipts_do_not_create_trust_or_cross_stores(store, tmp_path):
    p = writer()
    p._owner_ids = {"owner"}
    p.sync_turn(USER, "好的", messages=parts(), turn_author={"id": "guest"})
    assert b" | participant | " in journal()
    assert p.voice_archive_status(parts()) == dict(recorded=1, filtered=1, missing=0, review=0, forgotten=0)
    with StoreContext(str(tmp_path / "other")).bind():
        assert p.voice_archive_status(parts())["missing"] == 2
        p.sync_turn(USER, REPLY, messages=parts(), turn_author={"id": "owner"})
        assert b" | user | " in journal()
    assert b" | user | " not in journal()


def test_overlap_rejected_and_separate_suffix_accepted(store):
    p = writer()
    p.sync_turn(USER, REPLY, messages=parts())
    before = journal()
    mixed = parts(roles=("user", "assistant", "assistant"))
    p.sync_turn(USER, REPLY+"\nnew part", messages=mixed)
    assert journal() == before and p.voice_archive_status(mixed)["missing"] == 1
    p.sync_turn("", "new part", messages=mixed[-1:])
    assert journal().count(b"new part") == 1 and p.voice_archive_status(mixed)["recorded"] == 3


@pytest.mark.parametrize("stage", ["scrub", "binding", "promotion", "fallback"])
def test_failed_writes_require_reconciliation_without_untracked_retry(store, monkeypatch, stage):
    from nexsandglass.runtime import orchestrator, promotion
    failed = Mock(side_effect=RuntimeError("simulated failure"))
    if stage == "scrub":
        monkeypatch.setattr(NexSandglassProvider, "_scrub_turn", failed)
    elif stage == "binding":
        monkeypatch.setattr(voice_archive.Claim, "bind", failed)
    elif stage == "promotion":
        monkeypatch.setattr(promotion.PromotionEngine, "observe", failed)
    else:
        monkeypatch.setattr(orchestrator, "get_orchestrator", failed)
    p = writer()
    p.sync_turn(USER, REPLY, messages=parts())
    assert failed.called
    before = journal()
    assert before.count(USER.encode()) == int(stage == "promotion")
    assert p.voice_archive_status(parts())["review"] == 2
    writer().sync_turn(USER, REPLY, messages=parts())
    writer().on_session_end([dict(r, content=USER) for r in parts()])
    assert journal() == before


def test_legacy_chat_metadata_is_not_a_voice_write(store):
    p = NexSandglassProvider()
    for _ in range(2):
        p.sync_turn(USER, REPLY, messages=parts())
    assert journal().count(USER.encode()) == 2
    assert p.voice_archive_status(parts())["missing"] == 2


def archive_db(tmp_path, rows):
    path = tmp_path / "state.db"
    with sqlite3.connect(path) as db:
        db.executescript(_SCHEMA)
        db.execute("ALTER TABLE messages ADD COLUMN platform_message_id TEXT")
        db.execute("INSERT INTO sessions(id,source,started_at) VALUES('saved','desktop',1700000000)")
        for row in rows:
            text = USER if row["role"] == "user" else REPLY
            db.execute("INSERT INTO messages(session_id,role,content,timestamp,platform_message_id)"
                       " VALUES('saved',?,?,1700000000,?)", (row["role"], text, row["platform_message_id"]))
    db = history.HermesDB(str(path))
    return db, history.session_turns(db, db.sessions()[0])


def test_history_first_then_archive_and_same_words_elsewhere(store, tmp_path):
    db, turns = archive_db(tmp_path, parts()+parts("other"))
    result = history.write_turns(db, history._provider(), turns)
    assert result["skipped_dupes"] == 0
    before = journal()
    assert before.count(USER.encode()) == before.count(REPLY.encode()) == 2
    for call in ["call:one", "other"]:
        writer().sync_turn(USER, REPLY, messages=parts(call))
    assert journal() == before


def test_forgotten_receipt_survives_purge_and_late_import(store, tmp_path):
    from nexsandglass.core import erasure
    receipts = parts(roles=("user", "user", "assistant"))
    db, turns = archive_db(tmp_path, receipts)
    p = writer()
    p.sync_turn(USER, REPLY, messages=receipts)
    mid = next(r["mem_id"] for r in memid.iter_all() if r["sender"] == "user")
    assert erasure.forget({"mem_id": mid}, apply=True, mode="purge")["ok"]
    assert p.voice_archive_status(receipts)["forgotten"] == 2
    p.sync_turn(USER, REPLY, messages=receipts)
    assert history.write_turns(db, history._provider(), turns)["skipped_dupes"] == 3
    assert USER.encode() not in journal() and memid.get(mid) is None


def test_uncertain_receipt_stops_import_before_watermark(store, tmp_path):
    db, turns = archive_db(tmp_path, parts())
    voice_archive.reserve(voice_archive.parse(parts()))
    with pytest.raises(history.ArchiveReview):
        history.write_turns(db, history._provider(), turns)
    assert history.done_upto(memid.get_conn(), db.path, "saved") == 0
    assert not journal()


def test_import_matches_pre_upgrade_writes_without_assigning_new_identity(store, tmp_path):
    from datetime import datetime
    from nexsandglass.core import clock
    db, turns = archive_db(tmp_path, parts())
    with clock.frozen(datetime.fromtimestamp(1700000000)):
        NexSandglassProvider().sync_turn(USER, REPLY)
    before = journal()
    assert history.write_turns(db, history._provider(), turns) == {"turns": 0, "skipped_dupes": 2}
    assert journal() == before
    assert writer().voice_archive_status(parts())["missing"] == 2


def test_import_out_of_order_cannot_checkpoint_past_uncertain_receipt(store, tmp_path):
    db, turns = archive_db(tmp_path, parts())
    turns[1]["ts"] -= 1
    voice_archive.reserve(voice_archive.parse(parts()[:1]))
    with pytest.raises(history.ArchiveReview):
        history.write_turns(db, history._provider(), turns)
    assert writer().voice_archive_status(parts()[1:])["recorded"] == 1
    assert history.done_upto(memid.get_conn(), db.path, "saved") == 0


def test_failed_rebind_blocks_sync_and_end_even_with_previous_store(store, monkeypatch):
    p = NexSandglassProvider()
    p._initialized = True
    p._store_context = store
    p._voice_recall_open = True
    monkeypatch.setattr(p, "_load_settings", Mock(side_effect=RuntimeError("profile load failed")))
    with pytest.raises(RuntimeError, match="profile load failed"):
        p.initialize(session_id="other", voice_archive_protocol=voice_archive.PROTOCOL)
    p.sync_turn(USER, REPLY, messages=parts())
    p.on_session_end([dict(r, content=USER) for r in parts()])
    assert not journal()
    assert p.voice_archive_status(parts())["missing"] == 2
