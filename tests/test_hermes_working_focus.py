"""Public provider hooks and the final prefetch budget govern one-turn context."""
import pytest

from nexsandglass.core.memory_provider import NexSandglassProvider
from nexsandglass.runtime import forget, observe

FACT = "The brass key is in the turquoise bowl."


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXSANDBASE_HOME", str(tmp_path / "store"))
    p = NexSandglassProvider()
    p.initialize("call", hermes_home=str(tmp_path), platform="cli")
    with p._store_context.bind():
        assert observe(FACT, source="user", force_promote=True).ok
    return p


def ask(p, turn, text, session="call"):
    p.on_turn_start(turn, text)
    return p.prefetch(text, session_id=session)


@pytest.mark.parametrize("event", ["rewind", "reset", "forget", "new-session", "end", "shutdown"])
def test_focus_cannot_survive_invalidation(provider, event):
    p = provider
    assert FACT in ask(p, 1, "brass key turquoise")
    mid, = p.context_trace("hermes_prefetch")["evidence_ids"]
    session = "call"
    if event == "forget":
        with p._store_context.bind():
            assert forget({"mem_id": mid})["ok"]
    elif event == "new-session":
        session = "other"
        p.on_session_switch(session)
    elif event == "end":
        p.on_session_end([])
    elif event == "shutdown":
        p.shutdown()
    else:
        p.on_session_switch(session, reset=event == "reset", rewound=event == "rewind")
    assert FACT not in ask(p, 2, "它放在哪儿？", session)


@pytest.mark.parametrize("session,platform", [("conduit-voice", "cli"), ("call", "conduit_voice")])
def test_shared_voice_provider_never_carries_focus(provider, session, platform):
    p = provider
    p.initialize(session, hermes_home=p._hermes_home, platform=platform)
    assert FACT in ask(p, 1, "brass key turquoise", session)
    assert FACT not in ask(p, 2, "它放在哪儿？", session)


def test_followup_respects_budget_and_only_one_turn(provider):
    p = provider
    assert FACT in ask(p, 1, "brass key turquoise")
    assert FACT in ask(p, 2, "它放在哪儿？")
    assert FACT not in ask(p, 3, "它放在哪儿？")
    assert FACT in ask(p, 4, "brass key turquoise")
    p._prefetch_budget = 1
    assert not ask(p, 5, "它放在哪儿？")
    assert not p.context_trace("hermes_prefetch")["evidence_ids"]
    assert p.recall_status() is None


def test_source_removed_during_render_is_omitted(provider, monkeypatch):
    p = provider
    assert FACT in ask(p, 1, "brass key turquoise")
    mid, = p.context_trace("hermes_prefetch")["evidence_ids"]
    original = p._render_context

    def forget_after_render(request, sections, **kwargs):
        packet, trace = original(request, sections, **kwargs)
        if FACT in packet.text:
            assert forget({"mem_id": mid})["ok"]
        return packet, trace

    monkeypatch.setattr(p, "_render_context", forget_after_render)
    assert FACT not in ask(p, 2, "它放在哪儿？")
    trace = p.context_trace("hermes_prefetch")
    assert not trace["evidence_ids"] and "working_focus_changed" in trace["reason_codes"]
