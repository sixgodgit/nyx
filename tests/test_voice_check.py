"""Public voice checks exercise isolated real recall. Model tests need no weights."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from nexsandglass import voice_check as check
from nexsandglass.__main__ import main


def test_real_lexical_replay_uses_only_temporary_profiles(tmp_path, monkeypatch, capsys):
    for name in ("NEXSANDBASE_HOME", "HOME", "HERMES_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("NYX_VAULT_KEY", "do-not-inherit")
    monkeypatch.setenv("NYX_EMBED", "api")
    monkeypatch.setenv("NYX_CONTEXT_TOKENS", "0")
    for path in ("nyx.json", "nyx.db", "vault.key", "vault.db"):
        (tmp_path / path).write_bytes(b"untouched")
    assert main(["voice-check"]) == 0
    stdout = capsys.readouterr().out
    report = json.loads(stdout)
    assert report["input"] == "reference_text"
    assert report["provider_calls"] == 22
    assert report["retrieved"] == report["targets"] == 20
    assert report["unrelated"] == report["stale_sources"] == 0
    assert report["empty_controls"] == report["negative_controls"] == 2
    assert report["model"] is report["device_delivery"] is report["live_model_use"] is None
    assert report["payload_bytes"] == 449 and report["lookup_ms"]["p50"] <= report["lookup_ms"]["p95"]
    assert "do-not-inherit" not in stdout and "locker 718" not in stdout
    assert sorted(p.read_bytes() for p in tmp_path.iterdir()) == [b"untouched"] * 4


def test_question_template_contains_no_answers(capsys):
    assert main(["voice-check", "--questions"]) == 0
    raw = capsys.readouterr().out
    assert json.loads(raw) == check.QUESTIONS
    assert not any(n in raw for case in check.CASES.values() for n in case[2:] if n)


@pytest.mark.parametrize("value", ['{}', '[]', '{"key":"private","key":"private"}', '"private"',
                                   json.dumps(dict(check.QUESTIONS, key="")),
                                   json.dumps(dict(check.QUESTIONS, key="private 482")),
                                   json.dumps(dict(check.QUESTIONS, key="private"*100)),
                                   json.dumps(dict(check.QUESTIONS, key=5)), "private"*6000])
def test_bad_transcripts_never_echo_inputs(tmp_path, capsys, value):
    path = tmp_path / "private"
    path.write_text(value)
    assert main(["voice-check", "--transcripts", str(path)]) == 2
    output = capsys.readouterr()
    assert output.out == "" and "private" not in output.err
    assert main(["voice-check", "--transcripts", ""]) == 2


def _trials():
    return {k: [dict(hit=bool(n), text=n, unrelated=False, stale=False, ms=i)
                for i, n in enumerate(v[2:] if v[1] else [""])] for k, v in check.CASES.items()}


def test_inference_has_no_answer_key_and_needs_both_evidence_arms_and_a_control(monkeypatch, tmp_path, capsys):
    trials = _trials()
    calls = []

    def respond(llm, question, text):
        calls.append(question)
        if question == check.QUESTIONS["key"] and text:
            return "718"
        if question == "supplied private" and not text:
            return "317"
        if question == check.QUESTIONS["shoes"] and not text:
            return "999"
        return text or "UNKNOWN"

    monkeypatch.setattr(check, "_isolated", lambda questions: trials)
    path = tmp_path / "supplied.json"
    questions = dict(check.QUESTIONS, umbrella="supplied private")
    path.write_text(json.dumps(questions))
    assert main(["voice-check", "--transcripts", str(path)]) == 0
    output = capsys.readouterr().out
    assert "private" not in output and json.loads(output)["input"] == "supplied_transcripts"
    monkeypatch.setattr(check, "_answer", respond)
    trials["camera"][1]["hit"] = False
    model = check._score(questions, trials, object())["model"]
    assert calls.count("supplied private") == 3 and len(calls) == 34
    assert model == dict(exact=18, pairs=10, paired=6, changed_with_evidence=7, baseline_unknown=8,
                         negative_unknown=2, old_number=2, corrected_targets=6)


def test_model_input_is_one_independent_question_and_the_rendered_block_only():
    seen = []
    llm = SimpleNamespace(reset=lambda: seen.append("reset"), create_chat_completion=lambda **kw:
                          seen.append(kw["messages"]) or {"choices": [{"message": {"content": "UNKNOWN"}}]})
    for text in ("", "Memory block"):
        assert check._answer(llm, "Q", text) == "UNKNOWN"
    assert seen[::2] == ["reset", "reset"]
    assert seen[1][1] == seen[3][1] == {"role": "user", "content": "Q"}
    assert seen[1][0]["content"] + "Memory block" == seen[3][0]["content"]


@pytest.mark.parametrize("fault", [dict(status="error"), dict(status="expired"), dict(request_id=""),
                                   dict(turn_id="earlier"), dict(text_sha256="bad"), dict(revision=2),
                                   dict(reason_codes=["recall_unavailable"]), dict(evidence_ids=["other"])])
def test_empty_control_must_have_a_matching_successful_trace(fault):
    trace = dict(channel=check.CHANNEL, status="empty", request_id="r", evidence_ids=[], reason_codes=[],
                 text_sha256=hashlib.sha256(b"").hexdigest())

    def recall(q, session_id, voice_turn, **kwargs):
        trace.update(session_id=session_id, turn_id=voice_turn["turn_id"], revision=voice_turn["revision"])
        trace.update(fault)
        return ""

    provider = SimpleNamespace(voice_recall_block=recall, context_trace=lambda _: trace)
    with pytest.raises(ValueError, match="unmatched voice output"):
        check._lookup(provider, "question")
