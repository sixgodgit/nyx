"""M2-05 scores explicit confirmations and labels without exporting evidence."""
import json

import pytest

from benchmarks.interaction_eval import FIXTURE, evaluate, main


def sample(**trace):
    return {"trace": {"request_id": "private-request", "evidence_ids": ["new"], **trace},
            "required_ids": ["new"], "relevant_ids": ["new", "optional"], "stale_ids": ["old"]}


def test_synthetic_scenarios_account_for_coverage_and_adverse_events():
    report = evaluate(json.loads(FIXTURE.read_text(encoding="utf-8")))
    assert report["turns"] == 9
    assert {name: (rate["positive"], rate["observed"], rate["unknown"])
            for name, rate in report["rates"].items()} == {
        "queued": (2, 3, 6), "sent": (6, 8, 1), "applied": (6, 8, 1),
        "model_used": (4, 5, 4), "required_visible": (3, 4, 1), "required_used": (1, 2, 3),
        "stale_use": (1, 2, 3), "unrelated_injection": (3, 8, 1), "late_application": (1, 5, 1),
        "followup_asked": (2, 8, 1), "disruptive_followup": (1, 2, 0), "asr_error": (1, 4, 5)}
    assert report["latency_ms"] == {"observed": 5, "unknown": 1, "p50": 300, "p95": 830}


@pytest.mark.parametrize("confirmation", [{}, {"queued": True}, {"sent": True}])
def test_transport_does_not_establish_application_or_use(confirmation):
    result = evaluate([sample(**confirmation)])
    for key in ("applied", "model_used", "required_visible", "required_used", "unrelated_injection"):
        assert result["rates"][key] == {"positive": 0, "observed": 0, "unknown": 1, "rate": None}
    assert result["latency_ms"]["p50"] is None


def test_relevance_is_separate_from_required_evidence_and_from_model_use():
    row = sample(sent=True, applied=True, evidence_ids=("new", "optional"),
                 model_used=True, used_evidence_ids=("optional",))
    rates = evaluate([row])["rates"]
    assert rates["model_used"]["rate"] == rates["required_visible"]["rate"] == 1
    assert rates["required_used"]["rate"] == rates["unrelated_injection"]["rate"] == 0
    row["required_ids"].append("another")
    row["relevant_ids"].append("another")
    assert evaluate([row])["rates"]["required_visible"]["rate"] == 0


@pytest.mark.parametrize("bad", [
    {"applied": True}, {"sent": True, "queued": False}, {"applied": 1}, {"queued": "true"},
    {"sent": False, "model_used": False, "used_evidence_ids": []},
    {"sent": True, "applied": True, "model_used": False},
    {"sent": True, "applied": True, "model_used": True, "used_evidence_ids": []},
    {"sent": True, "applied": True, "model_used": False, "used_evidence_ids": ["new"]},
    {"sent": True, "applied": True, "model_used": True, "used_evidence_ids": ["old"]},
    {"sent": True, "applied": True, "used_evidence_ids": ["new"]},
    {"request_id": " "}, {"evidence_ids": "new"}, {"evidence_ids": ["new", "new"]},
    {"channel": "conduit_voice_recall", "evidence_ids": [], "status": "partial", "sent": True},
    {"channel": "conduit_voice_recall", "evidence_ids": [], "queued": True},
    {"channel": "hermes_retrieval"}, {"status": "expired", "sent": True},
])
def test_rejects_inconsistent_or_invalid_traces(bad):
    with pytest.raises(ValueError):
        evaluate([sample(**bad)])


@pytest.mark.parametrize("bad", [
    {"required_ids": ["missing"]}, {"stale_ids": ["new"]}, {"relevant_ids": None},
    {"asr_error": 0}, {"late": False}, {"latency_ms": 0}, {"disruptive": True},
])
def test_rejects_inconsistent_turn_labels(bad):
    with pytest.raises(ValueError):
        evaluate([{**sample(), **bad}])


@pytest.mark.parametrize("bad", [-1, True, float("inf"), float("nan")])
def test_requires_valid_latency(bad):
    with pytest.raises(ValueError):
        evaluate([{**sample(sent=True, applied=True), "latency_ms": bad}])


def test_does_not_score_replays_or_multiple_revisions_as_independent_turns():
    with pytest.raises(ValueError, match="duplicate request"):
        evaluate([sample(), sample()])
    scope = dict(channel="conduit_voice_recall", session_id="room", turn_id="utterance")
    with pytest.raises(ValueError, match="final revision"):
        evaluate([sample(**scope, revision=1), sample(**scope, request_id="later", revision=2)])


def test_cli_outputs_aggregates_only_and_redacts_parse_errors(tmp_path, capsys):
    source, output = tmp_path / "input.json", tmp_path / "report.json"
    main([])
    assert json.loads(capsys.readouterr().out)["source"] == "synthetic"
    source.write_text(json.dumps([{**sample(), "note": "private transcript"}]))
    main(["--input", str(source), "--json", str(output)])
    text = output.read_text()
    assert json.loads(text)["source"] == "supplied_labels"
    assert "private" not in text and "optional" not in text
    source.write_text('[{"trace": {}, "trace": "private-value"}]')
    with pytest.raises(SystemExit) as exc:
        main(["--input", str(source)])
    assert exc.value.code == 2 and "private-value" not in capsys.readouterr().err


def test_generation_trace_is_accepted_without_implying_application():
    from nexsandglass.runtime.composition import ContextItem, ContextSection
    from nexsandglass.runtime.contracts import EvidenceRef, RecallRequest
    from nexsandglass.runtime.host_context import render_host_context

    req = RecallRequest(query="Where?", session_id="room", turn_id="1", channel="hermes_prefetch")
    ref = EvidenceRef(memory_id="derived", source_mem_id="new")
    item = ContextItem("key", "Private content", evidence=(ref,))
    _, trace = render_host_context(req, [ContextSection("retrieval", items=(item,))])
    assert trace.evidence_ids == ("new",)
    report = evaluate([{**sample(), "trace": trace.to_dict()}])
    assert report["rates"]["required_visible"]["unknown"] == 1
    assert req.request_id not in str(report)
