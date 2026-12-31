"""Bounded voice reads preserve complete canonical evidence and store identity."""
from pathlib import Path
from types import SimpleNamespace
import threading
import time
from unittest.mock import Mock

import pytest

from nexsandglass.core import memid, provenance
from nexsandglass.core.memory_provider import NexSandglassProvider
from nexsandglass.engram.types import MemoryObject
from nexsandglass.runtime import (ContextItem, ContextSection, EvidenceRef, LanguageContext,
                                 RecallRequest, observe, forget, restore)
from nexsandglass.runtime.composition import estimate_tokens
from nexsandglass.runtime.facade import MemoryContext
from nexsandglass.runtime.host_context import recall_host_context, render_host_context
from nexsandglass.runtime.presentation import PresentationOptions


@pytest.fixture
def provider(tmp_path, monkeypatch):
    import nexsandglass_hermes as config
    monkeypatch.delenv("NEXSANDBASE_HOME", raising=False)
    monkeypatch.setattr(NexSandglassProvider, "_warm_async", lambda self: None)
    home = tmp_path/"hermes"
    config.save_config({"data_dir": str(tmp_path/"memory"), "semantic": "off", "auto_purge": "off",
                        "prefetch_tokens": 1000, "context_tokens": 2000}, str(home))
    p = NexSandglassProvider()
    p.initialize("voice-fixture", hermes_home=str(home), platform="conduit_voice", agent_context="primary")
    yield p
    p.shutdown()
    memid.close_store_connections()


def record(provider, text, source="user"):
    with provider._store_context.bind():
        assert observe(text, source=source, force_promote=True).ok
        return next(r["mem_id"] for r in memid.iter_all() if r["text"] == text)


def candidates(monkeypatch, provider, pairs):
    """Fault-inject retrieval candidates; binding/hydration/rendering stay real."""
    from nexsandglass.runtime import orchestrator
    objects = []
    with provider._store_context.bind():
        for mid, summary in pairs:
            row = memid.get(mid) if mid else None
            objects.append(MemoryObject(memory_id="derived:"+str(len(objects)), content=summary,
                provenance="wthread", source_id=str(row["line_start"]) if row else None,
                origin="user", trust_signal="trusted", valid_from="unrelated-derived-window"))
    def lookup(query, budget, **kwargs):
        request = kwargs["request"]
        mc = MemoryContext(objects=objects, candidate_mode=True)
        mc.packet = orchestrator._context_packet(mc, request, False)
        return mc
    monkeypatch.setattr(orchestrator, "get_orchestrator", lambda: SimpleNamespace(
        recall_planner=SimpleNamespace(recall=lookup)))
    return objects


def section(text, *, required=False):
    return (ContextSection("retrieval", "Original evidence", (
        ContextItem("original", text, required=required, evidence=(EvidenceRef("source", "source"),)),)),)


@pytest.mark.parametrize("text", [
    "I am allergic to peanuts,\nbut peanut oil has not been assessed.",
    "我对花生过敏，\n但是花生油还没有确认。",
    "Cobalt case note 🌙\nNOT approved for use on Mondays.",
])
def test_utf8_admission_keeps_the_whole_item_and_its_framing(text):
    request = RecallRequest("question", token_budget=1000)
    unbounded, _ = render_host_context(request, section(text, required=True))
    size = len(unbounded.text.encode("utf-8"))
    fitted, _ = render_host_context(request, section(text, required=True), max_utf8_bytes=size)
    assert fitted.text == unbounded.text and fitted.evidence == unbounded.evidence
    assert fitted.est_tokens == estimate_tokens(fitted.text) <= request.token_budget
    rejected, trace = render_host_context(request, section(text, required=True), max_utf8_bytes=size-1)
    assert rejected.text == "" and rejected.evidence == () and rejected.status == "error"
    assert trace.required_omitted == (("retrieval", "original"),)


def test_utf8_and_token_and_character_caps_are_independent():
    request = RecallRequest("question", token_budget=100)
    sections = (ContextSection("retrieval", "Facts", (
        ContextItem("long", "超长条件"*40+"\n仍未确认，不能推断。", evidence=(EvidenceRef("long", "long"),)),
        ContextItem("short", "杯子在书桌。", evidence=(EvidenceRef("short", "short"),)))),)
    packet, trace = render_host_context(request, sections, max_chars=90, max_utf8_bytes=90)
    assert "杯子在书桌。" in packet.text and "超长条件" not in packet.text
    assert len(packet.text.encode()) <= 90 and len(packet.text) <= 90
    assert packet.est_tokens == estimate_tokens(packet.text) <= 100
    assert {e.source_mem_id for e in packet.evidence} == {"short"}
    assert trace.omitted_count == 1


def test_presentation_is_included_in_the_byte_cap():
    request = RecallRequest("question", token_budget=1000,
                            language=LanguageContext(response_language="zh", response_basis="user"))
    source = section("I am not allergic to peanuts.", required=True)
    full, _ = render_host_context(request, source, presentation=PresentationOptions("zh"))
    assert len(full.text.encode()) > len(source[0].items[0].text.encode())
    packet, _ = render_host_context(request, source, presentation=PresentationOptions("zh"),
                                    max_utf8_bytes=len(full.text.encode())-1)
    assert not packet.text and not packet.evidence


@pytest.mark.parametrize("value", [-1, True, False, 1.5, "500"])
def test_invalid_byte_limits_fail_before_reading_sources(monkeypatch, value):
    from nexsandglass.runtime import orchestrator
    spy = Mock(side_effect=AssertionError("must not read sources"))
    monkeypatch.setattr(orchestrator, "get_orchestrator", spy)
    with pytest.raises(ValueError):
        render_host_context(RecallRequest("query"), (), max_utf8_bytes=value)
    with pytest.raises(ValueError):
        recall_host_context(RecallRequest("query"), max_utf8_bytes=value)
    spy.assert_not_called()


def test_default_render_export_is_unchanged():
    request = RecallRequest("question")
    default, trace = render_host_context(request, section("Original evidence"))
    explicit, explicit_trace = render_host_context(request, section("Original evidence"), max_utf8_bytes=None)
    assert default.to_dict() == explicit.to_dict() and trace.to_dict() == explicit_trace.to_dict()
    assert "max_utf8_bytes" not in default.to_dict()


def test_zero_byte_budget_does_not_read_sources(monkeypatch):
    from nexsandglass.runtime import orchestrator
    lookup = Mock(side_effect=AssertionError("zero-byte lookup must not read sources"))
    monkeypatch.setattr(orchestrator, "get_orchestrator", lookup)
    packet, trace, context = recall_host_context(RecallRequest("question"), max_utf8_bytes=0)
    assert not packet.text and not packet.evidence and packet.est_tokens == 0
    assert context is None and trace.rendered_tokens == 0
    lookup.assert_not_called()


@pytest.mark.parametrize("text,query", [
    ("I am allergic to peanuts,\nbut peanut oil has not been assessed.", "Am I allergic to peanuts?"),
    ("我对花生过敏，\n但是花生油还没有确认。", "我对花生过敏吗？"),
])
def test_voice_reads_full_original_with_an_honest_trace_and_no_writes(provider, monkeypatch, text, query):
    mid = record(provider, text)
    with provider._store_context.bind():
        before = memid.get(mid)
        origin = provenance.get(mid)
        journal = Path(memid._journal_path())
        raw = journal.read_bytes()
    provider._warm_thread = SimpleNamespace(is_alive=lambda: True, join=Mock(side_effect=AssertionError("warm join")))
    output = provider.voice_recall_block(query, session_id="call-1", timeout_seconds=3)
    assert text in output and len(output.encode()) <= 500
    provider._warm_thread.join.assert_not_called()
    trace = provider.context_trace("conduit_voice_recall")
    assert mid in trace["evidence_ids"] and trace["sent"] is None and trace["applied"] is None
    assert trace["rendered_tokens"] == estimate_tokens(output) <= trace["token_budget"]
    with provider._store_context.bind():
        assert memid.get(mid) == before and provenance.get(mid) == origin
        assert journal.read_bytes() == raw


@pytest.mark.parametrize("reason", ["expired", "same_utterance", "too_small"])
def test_scoped_followup_requires_a_current_deliverable_focus(provider, reason):
    from uuid import uuid4
    call, first = str(uuid4()), str(uuid4())
    session = "conduit-voice:" + call
    text = "I am allergic to peanuts, but peanut oil has not been assessed."
    record(provider, text)
    scope = {"call_id": call, "turn_id": first, "revision": 3}
    assert text in provider.voice_recall_block("Am I allergic to peanuts?", session_id=session,
                                               voice_turn=scope, timeout_seconds=3)
    trace = provider.context_trace("conduit_voice_recall")
    assert (trace["turn_id"], trace["revision"]) == (first, 3)
    if reason == "expired":
        provider._voice_cursors[call] = provider._voice_cursors[call]._replace(expires=0)
    scope.update(previous_revision=3, revision=4)
    if reason != "same_utterance":
        scope["turn_id"] = str(uuid4())
    assert provider.voice_recall_block("What was that again?", session_id=session, voice_turn=scope,
                                       timeout_seconds=3, max_utf8_bytes=10 if reason == "too_small" else 500) == ""


def test_byte_cap_cannot_turn_multiple_voice_sources_into_a_single_focus(provider):
    from uuid import uuid4
    originals = ("The first cobalt capsule is in the red drawer.",
                 "The second cobalt capsule is in the blue pouch.")
    ids = {record(provider, text): text for text in originals}
    call = str(uuid4())
    session = "conduit-voice:" + call
    channel = "conduit_voice_recall"
    scope = dict(call_id=call, turn_id=str(uuid4()), revision=1)
    output = provider.voice_recall_block("cobalt capsule", session_id=session, voice_turn=scope,
                                         max_utf8_bytes=150, timeout_seconds=3)
    first = provider.context_trace(channel)
    assert first["status"] == "partial" and first["omitted_count"] == 1
    selected, = first["evidence_ids"]
    assert ids[selected] in output and len(output.encode()) <= 150

    scope.update(turn_id=str(uuid4()), revision=2, previous_revision=1)
    assert provider.voice_recall_block("Where is it now?", session_id=session, voice_turn=scope,
                                       timeout_seconds=3) == ""
    assert "voice_focus_unavailable" in provider.context_trace(channel)["reason_codes"]
    receipt = provider.context_trace(channel, request_id=first["request_id"])
    assert receipt["queued"] is True
    assert receipt["sent"] is receipt["applied"] is receipt["model_used"] is None


def test_short_derived_summary_cannot_sneak_past_long_original_qualifier(provider, monkeypatch):
    long = "Cobalt capsule record: " + "important qualifier "*25 + "\nNOT available on Mondays."
    short = "Cobalt capsule storage is the blue drawer."
    a, b = record(provider, long), record(provider, short)
    original_candidates = candidates(monkeypatch, provider, [(a, "Cobalt capsule is available."), (b, "Cobalt capsule is blue.")])
    text = provider.voice_recall_block("cobalt capsule", max_utf8_bytes=250, timeout_seconds=3)
    assert short in text and "is available" not in text and "important qualifier" not in text
    assert len(text.encode()) <= 250
    assert set(provider.context_trace("conduit_voice_recall")["evidence_ids"]) == {b}
    assert original_candidates[0].content == "Cobalt capsule is available."
    assert original_candidates[0].valid_from == "unrelated-derived-window"


def test_canonical_voice_references_have_current_identity_and_source_trust(provider, monkeypatch):
    text = "Cobalt capsule report is unverified."
    mid = record(provider, text, source="tool")
    candidates(monkeypatch, provider, [(mid, "Cobalt capsule report is trusted."), (None, "Cobalt capsule source is anonymous.")])
    with provider._store_context.bind():
        request = RecallRequest("cobalt capsule", token_budget=1000)
        packet, _, mc = recall_host_context(request, filter_relevance=True, _canonical_only=True)
        assert len(packet.evidence) == 1
        ref = packet.evidence[0]
        assert ref.memory_id == mid == ref.source_mem_id
        assert ref.origin == "tool" and ref.trust_signal != "trusted"
        assert ref.retrieval_source == "sandglass" and ref.valid_from == ref.valid_until == ""
        assert text in packet.text and "trusted." not in packet.text and "anonymous" not in packet.text
        assert mc.objects[0].type == "episodic" and mc.objects[0].structured is None


def test_default_recall_keeps_existing_derived_fact_contract(provider, monkeypatch):
    mid = record(provider, "Cobalt capsule original record.")
    candidates(monkeypatch, provider, [(mid, "Cobalt capsule derived fact.")])
    with provider._store_context.bind():
        packet, _, _ = recall_host_context(RecallRequest("cobalt capsule"), filter_relevance=True)
    assert "derived fact." in packet.text and "original record." not in packet.text


def test_voice_forget_restore_rechecks_sources(provider, monkeypatch):
    text = "Cobalt capsule is in the blue drawer."
    mid = record(provider, text)
    candidates(monkeypatch, provider, [(mid, "Cobalt capsule summary.")])
    assert text in provider.voice_recall_block("cobalt capsule", timeout_seconds=3)
    with provider._store_context.bind():
        assert forget({"mem_id": mid})["ok"]
    assert provider.voice_recall_block("cobalt capsule", timeout_seconds=3) == ""
    with provider._store_context.bind():
        assert restore(mid)["ok"]
    assert text in provider.voice_recall_block("cobalt capsule", timeout_seconds=3)


@pytest.mark.parametrize("gate", ["_system_required_missing", "_voice_required_missing"])
def test_missing_required_context_prevents_voice_substitution(provider, monkeypatch, gate):
    from nexsandglass.runtime import host_context
    monkeypatch.setattr(provider, gate, True)
    lookup = Mock(side_effect=AssertionError("must not substitute recall"))
    monkeypatch.setattr(host_context, "recall_host_context", lookup)
    assert provider.voice_recall_block("what should I eat") == ""
    lookup.assert_not_called()
    assert "required_context_unavailable" in provider.context_trace("conduit_voice_recall")["reason_codes"]


def test_zero_bytes_zero_time_and_closed_instances_do_not_read(provider, monkeypatch):
    from nexsandglass.runtime import host_context
    lookup = Mock(side_effect=AssertionError("must not read"))
    monkeypatch.setattr(host_context, "recall_host_context", lookup)
    assert provider.voice_recall_block("question", max_utf8_bytes=0) == ""
    assert provider.voice_recall_block("question", timeout_seconds=0) == ""
    assert NexSandglassProvider().voice_recall_block("question") == ""
    provider.shutdown()
    assert provider.voice_recall_block("question") == ""
    lookup.assert_not_called()


@pytest.mark.parametrize("options", [
    {"max_utf8_bytes": True}, {"max_utf8_bytes": -1}, {"max_utf8_bytes": 4001},
    {"timeout_seconds": True}, {"timeout_seconds": -1}, {"timeout_seconds": float("nan")},
    {"timeout_seconds": float("inf")}, {"timeout_seconds": 3.1},
])
def test_voice_limits_are_strict_before_any_state_access(options):
    with pytest.raises(ValueError):
        NexSandglassProvider().voice_recall_block("question", **options)


def test_voice_lock_wait_uses_the_request_deadline(provider):
    locked, release = threading.Event(), threading.Event()
    def hold():
        with provider._lock:
            locked.set()
            assert release.wait(5)
    thread = threading.Thread(target=hold)
    thread.start()
    assert locked.wait(2)
    try:
        start = time.monotonic()
        assert provider.voice_recall_block("question", timeout_seconds=.03) == ""
        assert time.monotonic()-start < .5
    finally:
        release.set()
        thread.join(2)
    assert not thread.is_alive()


def test_late_source_results_are_not_returned(provider, monkeypatch):
    from nexsandglass.core import memory_provider
    from nexsandglass.runtime import host_context
    def late(request, **kwargs):
        packet, trace = render_host_context(request, section("Cobalt capsule late evidence."))
        monkeypatch.setattr(memory_provider, "time", SimpleNamespace(monotonic=lambda: request.deadline+1))
        return packet, trace, None
    monkeypatch.setattr(host_context, "recall_host_context", late)
    assert provider.voice_recall_block("cobalt capsule") == ""
    trace = provider.context_trace("conduit_voice_recall")
    assert trace["status"] == "expired" and "deadline_exceeded" in trace["reason_codes"]


def test_original_subject_constraints_still_apply_to_derived_candidates(provider, monkeypatch):
    mid = record(provider, "My daughter is allergic to peanuts.")
    candidates(monkeypatch, provider, [(mid, "I am allergic to peanuts.")])
    assert provider.voice_recall_block("Am I allergic to peanuts?", timeout_seconds=3) == ""
    assert not provider.context_trace("conduit_voice_recall")["evidence_ids"]


def test_voice_read_keeps_the_shared_host_quota(provider, monkeypatch):
    from nexsandglass.runtime import host_context
    monkeypatch.setenv("NYX_CONTEXT_TOKENS", "100")
    provider._system_reserved_tokens = 60
    provider._voice_reserved_tokens = 70
    requests = []
    def lookup(request, **kwargs):
        requests.append(request)
        packet, trace = render_host_context(request, section("Cobalt capsule."), max_utf8_bytes=kwargs["max_utf8_bytes"])
        return packet, trace, None
    monkeypatch.setattr(host_context, "recall_host_context", lookup)
    output = provider.voice_recall_block("cobalt capsule")
    trace = provider.context_trace("conduit_voice_recall")
    assert output and requests[0].token_budget == 30
    assert trace["reserved_tokens"] == 70 and trace["rendered_tokens"] + 70 <= 100


def test_ambient_other_profile_cannot_change_a_voice_providers_store(provider, tmp_path):
    import nexsandglass_hermes as config
    own = "Cobalt capsule label is OWNER_A."
    other = "Cobalt capsule label is PRIVATE_PROFILE_B."
    a = record(provider, own)
    home = tmp_path/"second-hermes"
    config.save_config({"data_dir": str(tmp_path/"second-memory"), "semantic": "off"}, str(home))
    second = NexSandglassProvider()
    second.initialize("second-call", hermes_home=str(home), platform="conduit_voice")
    try:
        b = record(second, other)
        with second._store_context.bind():
            output = provider.voice_recall_block("cobalt capsule label", timeout_seconds=3)
        assert own in output and "PRIVATE_PROFILE_B" not in output
        ids = provider.context_trace("conduit_voice_recall")["evidence_ids"]
        assert a in ids and b not in ids
    finally:
        second.shutdown()


class ObservedLock:
    def __init__(self, target, watched_name, waiting):
        self.target, self.watched_name, self.waiting = target, watched_name, waiting
    def acquire(self, *args, **kwargs):
        if threading.current_thread().name == self.watched_name:
            self.waiting.set()
        return self.target.acquire(*args, **kwargs)
    def release(self):
        return self.target.release()
    def __enter__(self):
        self.acquire()
        return self
    def __exit__(self, *_):
        self.release()


def test_queued_read_cannot_follow_a_provider_rebind(provider, tmp_path, monkeypatch):
    import nexsandglass_hermes as config
    waiting, output = threading.Event(), []
    provider._lock = ObservedLock(provider._lock, "queued-voice", waiting)
    home = tmp_path/"other-home"
    config.save_config({"data_dir": str(tmp_path/"other-memory"), "semantic": "off"}, str(home))
    from nexsandglass.runtime import host_context
    lookup = Mock(side_effect=AssertionError("queued query must not follow new profile"))
    monkeypatch.setattr(host_context, "recall_host_context", lookup)
    with provider._lock:
        thread = threading.Thread(name="queued-voice", target=lambda: output.append(provider.voice_recall_block("cobalt capsule", timeout_seconds=3)))
        thread.start()
        assert waiting.wait(2)
        provider.initialize("other-call", hermes_home=str(home), platform="conduit_voice")
    thread.join(3)
    assert not thread.is_alive() and output == [""]
    lookup.assert_not_called()


def test_shutdown_invalidates_an_inflight_read_before_waiting_for_its_lock(provider, monkeypatch):
    from nexsandglass.runtime import host_context
    entered, finish, closing = threading.Event(), threading.Event(), threading.Event()
    provider._lock = ObservedLock(provider._lock, "closing-voice", closing)
    def blocked(request, **kwargs):
        entered.set()
        assert finish.wait(3)
        packet, trace = render_host_context(request, section("Cobalt capsule evidence."))
        return packet, trace, None
    monkeypatch.setattr(host_context, "recall_host_context", blocked)
    result = []
    read = threading.Thread(target=lambda: result.append(provider.voice_recall_block("cobalt capsule", timeout_seconds=3)))
    read.start()
    assert entered.wait(2)
    close = threading.Thread(name="closing-voice", target=provider.shutdown)
    close.start()
    assert closing.wait(2)
    finish.set()
    read.join(3); close.join(3)
    assert not read.is_alive() and not close.is_alive() and result == [""]


@pytest.mark.parametrize("obsolete_fails", [False, True])
def test_obsolete_initializer_cannot_inherit_a_newer_voice_publication(provider, tmp_path, monkeypatch, obsolete_fails):
    import nexsandglass_hermes as config
    queued, release = threading.Event(), threading.Event()
    real_lock = provider._lock

    class OrderedLock:
        def acquire(self, *args, **kwargs):
            if threading.current_thread().name == "obsolete-init":
                queued.set()
                assert release.wait(5)
            return real_lock.acquire(*args, **kwargs)
        def release(self):
            return real_lock.release()
        def __enter__(self):
            self.acquire()
            return self
        def __exit__(self, *_):
            self.release()

    provider._lock = OrderedLock()
    old_home, new_home = tmp_path/"old-home", tmp_path/"new-home"
    for home in (old_home, new_home):
        config.save_config({"data_dir": str(home/"memory"), "semantic": "off"}, str(home))
    original_initialize = provider._initialize_once
    def initialize_once():
        if obsolete_fails and provider._session_id == "obsolete":
            raise RuntimeError("initialization failed")
        return original_initialize()
    monkeypatch.setattr(provider, "_initialize_once", initialize_once)
    errors = []
    def obsolete():
        try:
            provider.initialize("obsolete", hermes_home=str(old_home), platform="conduit_voice")
        except RuntimeError as error:
            errors.append(str(error))
    thread = threading.Thread(name="obsolete-init", target=obsolete)
    thread.start()
    try:
        assert queued.wait(2)
        provider.initialize("newer", hermes_home=str(new_home), platform="conduit_voice")
        assert provider._voice_recall_open
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive()
    assert errors == (["initialization failed"] if obsolete_fails else [])
    assert not provider._voice_recall_open
    assert provider.voice_recall_block("cobalt capsule") == ""
    # A subsequent successful initialization can explicitly enable voice again.
    provider.initialize("fresh", hermes_home=str(new_home), platform="conduit_voice")
    assert provider._voice_recall_open


def _scoped_read(provider, call, revision, *, turn_id=None, timeout=3, previous=None):
    from uuid import uuid4
    turn = dict(call_id=call, turn_id=turn_id or str(uuid4()), revision=revision)
    if previous is not None:
        turn["previous_revision"] = previous
    return provider.voice_recall_block("What was that again?" if previous else "cobalt capsule",
        session_id="conduit-voice:" + call, voice_turn=turn, timeout_seconds=timeout)


@pytest.mark.parametrize("event", ["correction", "new_turn", "switch", "end", "other_call", "duplicate", "older"])
def test_voice_invalidates_before_waiting_for_profile_lock(provider, monkeypatch, event):
    from uuid import uuid4
    from nexsandglass.runtime import host_context
    call, turn = str(uuid4()), str(uuid4())
    entered, finish, waiting = threading.Event(), threading.Event(), threading.Event()
    provider._lock = ObservedLock(provider._lock, "later", waiting)
    calls, results = [], {}

    def lookup(request, **_):
        calls.append(request.revision)
        if len(calls) == 1:
            entered.set()
            finish.wait(3)
        packet, trace = render_host_context(request, section(f"evidence revision {request.revision}"))
        return packet, trace, None

    monkeypatch.setattr(host_context, "recall_host_context", lookup)
    def first():
        results["first"] = _scoped_read(provider, call, 2, turn_id=turn)

    def later():
        if event == "switch":
            provider.on_session_switch("new", rewound=True)
        elif event == "end":
            provider.on_session_end([])
        else:
            results["later"] = _scoped_read(provider, str(uuid4()) if event == "other_call" else call,
                {"duplicate": 2, "older": 1}.get(event, 3), turn_id=turn if event == "correction" else None)

    old, new = threading.Thread(target=first), threading.Thread(target=later, name="later")
    old.start()
    assert entered.wait(2)
    new.start()
    try:
        if event in ("older", "duplicate"):
            new.join(1)
            assert not new.is_alive()
        else:
            assert waiting.wait(2)
    finally:
        finish.set()
        old.join(3)
        new.join(3)
    assert not old.is_alive() and not new.is_alive()
    if event in ("other_call", "duplicate", "older"):
        assert "revision 2" in results["first"]
    else:
        assert results["first"] == ""
    if event in ("other_call", "new_turn", "correction"):
        assert "revision 3" in results["later"] and calls == [2, 3]
    else:
        assert calls == [2] and not results.get("later")
    if event in ("switch", "end"):
        assert not provider._voice_cursors
        assert not (provider.context_trace("conduit_voice_recall") or {}).get("evidence_ids")


def test_timed_out_new_revision_still_invalidates_focus(provider):
    from uuid import uuid4
    call = str(uuid4())
    record(provider, "The cobalt capsule label is blue.")
    assert "blue" in _scoped_read(provider, call, 1)
    result = []
    with provider._lock:
        thread = threading.Thread(target=lambda: result.append(_scoped_read(provider, call, 2, timeout=.02)))
        thread.start()
        thread.join(1)
    assert not thread.is_alive() and result == [""]
    assert not _scoped_read(provider, call, 3, previous=1)


def test_scoped_voice_rechecks_session_after_validation(provider, monkeypatch):
    from uuid import uuid4
    from nexsandglass.core import memory_provider as mp
    call = str(uuid4())
    validate = mp._VoiceTurn.validate
    def switched(turn, session):
        validate(turn, session)
        provider.on_session_switch("new", reset=True)
    monkeypatch.setattr(mp._VoiceTurn, "validate", switched)
    assert not _scoped_read(provider, call, 7)
    assert not provider._voice_cursors


def test_invalid_voice_revision_cannot_displace_valid_focus(provider):
    from uuid import uuid4
    call = str(uuid4())
    record(provider, "The cobalt capsule label is blue.")
    assert "blue" in _scoped_read(provider, call, 1)
    with pytest.raises(ValueError):
        _scoped_read(provider, call, 2, turn_id="invalid")
    with pytest.raises(ValueError):
        provider.voice_recall_block(query="x" * 501, session_id="conduit-voice:" + call,
            voice_turn=dict(call_id=call, turn_id=str(uuid4()), revision=2))
    assert "blue" in _scoped_read(provider, call, 2, previous=1)


def test_scoped_voice_slots_bound_pending_and_completed_reads(provider):
    from uuid import uuid4
    calls = [str(uuid4()) for _ in range(33)]
    for call in calls:
        _scoped_read(provider, call, 1, timeout=0)
    assert list(provider._voice_cursors) == calls[1:]
    provider.on_session_switch("next")
    assert not provider.context_trace("conduit_voice_recall")
    assert not provider._voice_cursors


@pytest.mark.parametrize("event", ["switch", "end", "correction"])
def test_queued_voice_is_retired_without_reading_sources(provider, monkeypatch, event):
    from uuid import uuid4
    from nexsandglass.runtime import host_context
    call = str(uuid4())
    waiting, output = threading.Event(), []
    provider._lock = ObservedLock(provider._lock, "queued", waiting)
    lookup = Mock(side_effect=AssertionError("obsolete transcript reached retrieval"))
    monkeypatch.setattr(host_context, "recall_host_context", lookup)
    with provider._lock:
        thread = threading.Thread(name="queued", target=lambda: output.append(_scoped_read(provider, call, 1)))
        thread.start()
        assert waiting.wait(2)
        if event == "switch":
            provider.on_session_switch("new")
        elif event == "end":
            provider.on_session_end([])
        else:
            assert not _scoped_read(provider, call, 2, timeout=0)
    thread.join(3)
    assert not thread.is_alive() and output == [""]
    lookup.assert_not_called()


def test_too_large_location_correction_never_falls_back_to_replaced_source(provider):
    from nexsandglass.core import clock
    query = "Where is my brass compass?"
    old = "My brass compass is in the blue jar."
    new = "Correction: My brass compass is now in the oak box. " + "Added detail. " * 28
    with clock.frozen("2026-03-01 10:00:00"):
        original = record(provider, old)
    with clock.frozen("2026-03-02 10:00:00"):
        corrected = record(provider, new)
    assert provider.voice_recall_block(query, max_utf8_bytes=160, timeout_seconds=3) == ""
    output = provider.voice_recall_block(query, max_utf8_bytes=800, timeout_seconds=3)
    assert new in output and old not in output
    assert provider.context_trace("conduit_voice_recall")["evidence_ids"] == (corrected,)
    with provider._store_context.bind():
        assert memid.get(original)["text"] == old
    assert old in provider.voice_recall_block("Where was my brass compass?", max_utf8_bytes=900, timeout_seconds=3)
