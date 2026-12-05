"""M2-01 through typed recall, the canonical store and the transport gate."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event
from time import monotonic

import pytest

from nexsandglass.core import memid
from nexsandglass.core.store_context import StoreScopeError
from nexsandglass.runtime import EvidenceRef, RecallRequest, StoreContext, WorkingMemory, forget, observe, recall_request, restore
from nexsandglass.runtime.contracts import packet_for


def write(store, text, source="user"):
    with store.bind():
        assert observe(text, source=source, force_promote=True).ok
        return next(row["mem_id"] for row in memid.iter_all() if row["text"] == text)


def request_for(task, query="Where is it now?", **kwargs):
    return RecallRequest(query, session_id="session", task_id=task.task_id, scene_id=task.scene_id,
                         turn_id="turn", working_version=task.version, **kwargs)


@pytest.mark.parametrize("question", ["它现在在哪？", "Where is it now?"])
def test_canonical_focus_resolves_anaphora_through_typed_recall(tmp_path, question):
    store = StoreContext(tmp_path / "profile")
    text = "备用钥匙放在陶瓷碗里。"
    focus = write(store, text)
    working = WorkingMemory(store, "session")
    task = working.activate("find-keys", scene_id="kitchen", scene_version=2, focus_id=focus)
    request = request_for(task, question, token_budget=600)

    with store.bind():
        plain = recall_request(RecallRequest(question, token_budget=600))
    assert text not in plain.text
    packet = recall_request(request, working_memory=working)
    assert text in packet.text
    assert {ref.source_mem_id for ref in packet.evidence} >= {focus}
    assert packet.working_version == task.version and packet.can_apply_to(request)
    assert "working_version" not in plain.to_dict()
    assert recall_request(request).reason_codes == ("working_scope_required",)
    assert working.sent_source_ids(task.version) == ()
    assert working.can_send(request, packet)
    assert not working.can_send(replace(request, revision=1), packet)
    assert working.record_sent(request, packet) and working.record_sent(request, packet)
    assert working.sent_source_ids(task.version).count(focus) == 1


def test_task_switch_and_resume_keep_pending_and_sent_state_scoped(tmp_path):
    store = StoreContext(tmp_path / "profile")
    focus = write(store, "The brass key is inside the blue cabinet.")
    pending = write(store, "The spare brass key should be returned to the lockbox.")
    working = WorkingMemory(store, "session")
    first = working.activate("find-key", scene_id="hall", scene_version=1,
                             focus_id=focus, pending_ids=[pending, pending])
    req = request_for(first, "Where is the brass key?")
    packet = recall_request(req, working_memory=working)
    assert working.record_sent(req, packet)
    assert [ref.source_mem_id for ref in working.pending_evidence(first.version)] == [pending]

    second = working.activate("other-task", scene_id="hall", scene_version=1)
    assert not working.finish_task(first.version)
    assert working.pending_evidence(second.version) == ()
    assert working.sent_source_ids(second.version) == ()
    assert not working.can_send(req, packet)
    assert recall_request(req, working_memory=working).reason_codes == ("working_scope_changed",)

    resumed = working.activate("find-key", scene_id="hall", scene_version=2,
                               focus_id=focus, pending_ids=(pending,))
    assert resumed.scene_version == 2 and resumed.version != first.version
    assert not packet.can_apply_to(replace(req, working_version=resumed.version))
    assert [ref.source_mem_id for ref in working.pending_evidence(resumed.version)] == [pending]
    assert working.finish_task(resumed.version)
    assert working.pending_evidence(resumed.version) == ()


def test_store_session_and_supplied_context_do_not_override_binding(tmp_path):
    a = StoreContext(tmp_path / "first", "a")
    b = StoreContext(tmp_path / "second", "b")
    focus = write(a, "The private music box is stored in the cabinet.")
    foreign = write(b, "The other profile stores a gold music box.")
    working = WorkingMemory(a, "session")
    task = working.activate("music-box", focus_id=focus, pending_ids=(foreign,))
    req = request_for(task)
    assert working.pending_evidence(task.version) == ()
    assert not recall_request(replace(req, session_id="other"), working_memory=working).text
    assert not recall_request(replace(req, scene_id="room"), working_memory=working).text
    assert recall_request(replace(req, context="other task details"), working_memory=working).reason_codes == (
        "working_context_conflict",)
    with b.bind():
        assert not recall_request(req, working_memory=working).text
        with pytest.raises(StoreScopeError):
            working.pending_evidence(task.version)
    assert "private music box" in recall_request(req, working_memory=working).text


def test_forgetting_blocks_pending_focus_and_previously_rendered_packets(tmp_path):
    store = StoreContext(tmp_path / "profile")
    focus = write(store, "The backup key is in the blue ceramic bowl.")
    working = WorkingMemory(store, "session")
    task = working.activate("keys", focus_id=focus, pending_ids=(focus,))
    req = request_for(task)
    packet = recall_request(req, working_memory=working)
    assert working.record_sent(req, packet)
    with store.bind():
        assert forget({"mem_id": focus})["ok"]
    assert working.pending_evidence(task.version) == ()
    assert working.sent_source_ids(task.version) == ()
    assert not working.can_send(req, packet)
    assert recall_request(req, working_memory=working).reason_codes == ("working_focus_unavailable",)
    with store.bind():
        assert restore(focus)["ok"]
    assert "backup key" in recall_request(req, working_memory=working).text


def test_replay_and_restart_rebuild_state_without_reusing_old_versions(tmp_path):
    store = StoreContext(tmp_path / "profile")
    focus = write(store, "The backup key is in the blue ceramic bowl.")
    original = WorkingMemory(store, "session")
    task = original.activate("keys", focus_id=focus, pending_ids=(focus,))
    req = request_for(task)
    packet = recall_request(req, working_memory=original)
    assert original.record_sent(req, packet)
    with store.bind():
        journal = (tmp_path / "profile" / "sandglass.txt").read_bytes()
    original.close()
    with pytest.raises(RuntimeError):
        original.activate("keys", focus_id=focus)

    replay = WorkingMemory(store, "session")
    assert not recall_request(req, working_memory=replay).text
    replay_task = replay.activate("keys", focus_id=focus, pending_ids=(focus,))
    assert replay_task.version != task.version
    assert not replay.can_send(req, packet)
    repeated = recall_request(request_for(replay_task), working_memory=replay)
    assert repeated.text == packet.text and repeated.evidence == packet.evidence
    assert replay.sent_source_ids(replay_task.version) == ()
    assert (tmp_path / "profile" / "sandglass.txt").read_bytes() == journal


@pytest.mark.parametrize("switch", ["task", "forget"])
def test_change_during_recall_discards_in_flight_results(tmp_path, monkeypatch, switch):
    from nexsandglass.runtime.orchestrator import NyxOrchestrator

    store = StoreContext(tmp_path / "profile")
    focus = write(store, "The backup key is in the blue ceramic bowl.")
    working = WorkingMemory(store, "session")
    task = working.activate("keys", focus_id=focus)
    req = request_for(task)
    started, release = Event(), Event()
    real_recall = NyxOrchestrator.recall_request

    def pause(orchestrator, enriched):
        result = real_recall(orchestrator, enriched)
        assert result.text
        started.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(NyxOrchestrator, "recall_request", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(recall_request, req, working_memory=working)
        try:
            assert started.wait(5)
            if switch == "task":
                working.activate("other")
            else:
                with store.bind():
                    assert forget({"mem_id": focus})["ok"]
        finally:
            release.set()
        packet = result.result(timeout=5)
    assert not packet.text and not packet.evidence
    expected = "working_scope_changed" if switch == "task" else "working_focus_changed"
    assert packet.reason_codes == (expected,)


def test_untrusted_focus_and_expired_request_never_expand_task(tmp_path):
    store = StoreContext(tmp_path / "profile")
    with store.bind():
        focus = memid.allocate("A tool reported the key in the kitchen.", sender="tool")
    working = WorkingMemory(store, "session")
    task = working.activate("keys", focus_id=focus, pending_ids=(focus,))
    assert working.pending_evidence(task.version) == ()
    assert recall_request(request_for(task), working_memory=working).reason_codes == ("working_focus_unavailable",)
    expired = recall_request(request_for(task, deadline=monotonic() - 1), working_memory=working)
    assert expired.status == "expired" and not expired.text
    with pytest.raises(ValueError):
        working.activate("keys", pending_ids=(focus,) * (WorkingMemory.MAX_PENDING + 1))
    with pytest.raises(ValueError):
        working.activate("keys", scene_version=True)


def test_oversized_focus_is_omitted_as_a_whole(tmp_path):
    store = StoreContext(tmp_path / "profile")
    text = "The backup key is in the blue ceramic bowl. " + "x" * WorkingMemory.MAX_FOCUS_CHARS
    focus = write(store, text)
    working = WorkingMemory(store, "session")
    task = working.activate("keys", focus_id=focus)
    result = recall_request(request_for(task), working_memory=working)
    assert result.reason_codes == ("working_focus_unavailable",)
    assert not result.text and not result.evidence


def test_sent_evidence_retains_only_the_most_recent_bounded_ids(tmp_path):
    store = StoreContext(tmp_path / "profile")
    with store.bind():
        mids = [memid.allocate(f"Evidence item {i}.", sender="user") for i in range(WorkingMemory.MAX_SENT + 2)]
    work = WorkingMemory(store, "session")
    task = work.activate("bounded-task")
    for batch in (mids[:4], mids[4:]):
        request = request_for(task)
        refs = tuple(EvidenceRef(memory_id=mid, source_mem_id=mid) for mid in batch)
        packet = packet_for(request, text="confirmed transport", evidence=refs, status="ready")
        assert work.record_sent(request, packet)
    assert work.sent_source_ids(task.version) == tuple(mids[2:])
