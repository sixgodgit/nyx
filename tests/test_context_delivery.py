"""M2-05 receipts. Exercise final provider output and actual profile binding."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest

from nexsandglass.core import context_delivery, followups, memid
from nexsandglass.runtime import ContextItem, ContextSection, EvidenceRef
from nexsandglass_hermes import delivery
from nexsandglass_hermes_commands import handle
from tests.test_voice_recall_budget import provider, record, candidates, _scoped_read  # noqa: F401

EVENT = "I have my driving test tomorrow morning."
SESSION = "voice-fixture"
VOICE = "conduit_voice_recall"


def prompt(p, channel="hermes_system", value=EVENT):
    request = p._context_request(channel, 1200)
    section = ContextSection("profile", "Facts", (
        ContextItem("key", value, evidence=(EvidenceRef("local-id", "source-id"),)),))
    packet, trace = p._render_context(request, (section,))
    p._remember_context(packet, trace)
    return packet.text, p.context_trace(channel)


def confirm(p, trace, stage, used=None):
    return p.confirm_context(trace["channel"], trace["request_id"], text_sha256=trace["text_sha256"],
                             stage=stage, used_evidence_ids=used)


@pytest.mark.parametrize("used", [[], ["source-id"]])
def test_assessment_is_explicit_bound_to_selected_ids_and_not_replayed(provider, used):
    p = provider
    text, tr = prompt(p)
    assert text and tr["stage"] == "generated"
    assert all(tr[k] is None for k in ("sent", "applied", "queued", "model_used", "used_evidence_ids"))
    for name in ("channel", "request_id", "text_sha256"):
        assert not confirm(p, dict(tr, **{name: "other"}), "sent")
    assert not confirm(p, tr, "applied")
    assert confirm(p, tr, "sent")
    assert not confirm(p, tr, "failed")
    assert not confirm(p, tr, "assessed", used)
    assert confirm(p, tr, "applied")
    assert p.context_trace("hermes_system")["model_used"] is None
    for invalid in [None, "source-id", ["other"], ["source-id", "source-id"], [False]]:
        assert not confirm(p, tr, "assessed", invalid)
    assert confirm(p, tr, "assessed", used)
    expected = tuple(used)
    used.append("another-id")
    assert not confirm(p, tr, "assessed", [])
    result = p.context_trace("hermes_system")
    assert result["model_used"] is bool(expected) and result["used_evidence_ids"] == expected
    assert p.delivery_report() == dict(generated=1, queued=0, sent=1, failed=0, applied=1, rejected=0,
                                       assessed=1, model_used=int(bool(expected)))
    assert EVENT not in repr(p._deliveries.records) and "source-id" not in repr(p.delivery_report())


def test_negative_outcomes_and_intermediate_traces(provider):
    p = provider
    _, intermediate = prompt(p, "hermes_retrieval")
    _, blank = prompt(p, value="")
    for tr in (intermediate, blank):
        assert not confirm(p, tr, "sent")
    assert not p.delivery_report()["generated"]
    _, tr = prompt(p)
    assert confirm(p, tr, "failed")
    assert not confirm(p, tr, "sent")
    _, tr = prompt(p)
    assert confirm(p, tr, "sent") and confirm(p, tr, "rejected")
    assert not confirm(p, tr, "applied") and not confirm(p, tr, "assessed", [])
    assert p.delivery_report()["failed"] == p.delivery_report()["rejected"] == 1


@pytest.mark.parametrize("event", ["new", "rewind", "reset", "turn", "end", "shutdown", "rebind", "expired"])
def test_old_confirmation_cannot_follow_a_transition(provider, event):
    p = provider
    _, tr = prompt(p, "hermes_prefetch")
    if event == "new":
        prompt(p, "hermes_prefetch")
    elif event == "turn":
        p.on_turn_start(1, "new")
    elif event in ("rewind", "reset"):
        p.on_session_switch(SESSION, reset=event == "reset", rewound=event == "rewind")
    elif event == "end":
        p.on_session_end([])
    elif event == "shutdown":
        p.shutdown()
    elif event == "rebind":
        p.initialize("new-session")
    else:
        p._deliveries.records[tr["request_id"]].created -= context_delivery.MAX_AGE
    assert not confirm(p, tr, "sent")
    if event not in ("new", "expired", "turn"):
        assert not p.context_trace("hermes_prefetch", request_id=tr["request_id"])


def test_bounded_trace_history(provider):
    _, tr = prompt(provider)
    for _ in range(context_delivery.MAX_RECORDS):
        prompt(provider)
    assert not provider.context_trace("hermes_system", request_id=tr["request_id"])
    assert provider.delivery_report()["generated"] == context_delivery.MAX_RECORDS


@pytest.mark.parametrize("case", ["match", "same-turn", "other-call", "absent", "incorrect"])
def test_queue_receipt_does_not_confirm_delivery_or_allow_stale_assessment(provider, monkeypatch, case):
    p = provider
    mid = record(p, "My cobalt capsule is in the cupboard.")
    candidates(monkeypatch, p, [(mid, "cobalt capsule")])
    call, turn = str(uuid4()), str(uuid4())
    assert _scoped_read(p, call, 2, turn_id=turn)
    first = p.context_trace(VOICE)
    _scoped_read(p, str(uuid4()) if case == "other-call" else call, 3,
                 turn_id=turn if case == "same-turn" else None,
                 previous={"absent": None, "incorrect": 1}.get(case, 2))
    old = p.context_trace(VOICE, request_id=first["request_id"])
    assert old["queued"] is (True if case == "match" else None)
    assert old["sent"] is old["applied"] is old["model_used"] is None
    assert confirm(p, first, "sent") is (case == "other-call")


def hooks_for(p, monkeypatch):
    monkeypatch.setattr(delivery, "hermes_home", lambda: p._hermes_home)
    hooks = {}
    p.register_delivery_hooks(SimpleNamespace(register_hook=hooks.__setitem__))
    params = dict(session_id=SESSION, turn_id="turn1", api_request_id="attempt1", started_at=1.5)
    return hooks, params


@pytest.mark.parametrize("callback", ["pre_api_request", "api_request_error", "post_api_request"])
def test_busy_retry_cannot_reuse_observations(provider, monkeypatch, callback):
    hooks, params = hooks_for(provider, monkeypatch)
    text, tr = prompt(provider)
    hooks["pre_api_request"](**params, system_prompt=text)
    with ThreadPoolExecutor(max_workers=1) as pool, provider._lock:
        pool.submit(hooks[callback], **params).result(timeout=2)
    hooks["post_api_request"](**params)
    assert provider.context_trace(tr["channel"])["applied"] is None


def test_separate_prompt_parts_and_private_session_counts(provider, monkeypatch):
    hooks, params = hooks_for(provider, monkeypatch)
    text, tr = prompt(provider)
    for parts in [[dict(type="text", text=text[:8]), dict(type="text", text=text[8:])],
                  [dict(type="tool_result", text=text)]]:
        hooks["pre_api_request"](**params, system_prompt=parts)
        hooks["post_api_request"](**params)
        assert not provider.delivery_report()["applied"]
    hooks["pre_api_request"](**params, system_prompt=[dict(type="text", text=text)])
    hooks["post_api_request"](**params)
    out = handle("delivery", session_id=SESSION)
    assert "confirmed applied 1" in out and "unknown" in out and EVENT not in out
    assert confirm(provider, tr, "assessed", ["source-id"])
    assert "1/1" in handle("delivery", session_id=SESSION)
    assert "1/1" not in handle("delivery", session_id="other")
    monkeypatch.setattr(delivery, "hermes_home", lambda: "/other-profile")
    assert "1/1" not in handle("delivery", session_id=SESSION)


def test_only_admitted_event_cools_across_channels(provider, monkeypatch):
    monkeypatch.delenv("NYX_FOLLOWUP_COOLDOWN_HOURS", raising=False)
    monkeypatch.setenv("NYX_NOW", "2026-03-01 12:00:00")
    second = "I have an interview the day after tomorrow."
    with provider._store_context.bind():
        mid = memid.allocate(EVENT + " " + second, sender="user")
        followups.refresh()
        assert len(followups.due()) == 2
    text = provider.voice_prompt_block()
    assert EVENT in text and second in text
    limited = provider.voice_prompt_block(max_chars=len(text)-1)
    assert (EVENT in limited) != (second in limited)
    trace = provider.context_trace("conduit_voice")
    assert trace["evidence_ids"] == (mid,)
    assert confirm(provider, trace, "sent")
    assert confirm(provider, trace, "applied")
    assert not confirm(provider, trace, "applied")
    system = provider.system_prompt_block()
    assert (EVENT in system) == (EVENT not in limited)
    assert (second in system) == (second not in limited)
