"""Public Pulse replay, privacy, and separate offline outcome scoring."""
import json
import subprocess

import pytest

from nexsandglass import pulse_check
from nexsandglass.__main__ import main


def test_synthetic_pulse_check_does_not_read_or_modify_active_profile(tmp_path, monkeypatch, capsys):
    for name in ("NEXSANDBASE_HOME", "HOME", "HERMES_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("NYX_VAULT_KEY", "never-print-me")
    monkeypatch.setenv("NYX_FOLLOW_UPS", "off")
    monkeypatch.setenv("NYX_EMBED", "api")
    for path in ("nyx.json", "nyx.db", "vault.key", "vault.db", "config.yaml", "recording_paused.json"):
        (tmp_path / path).write_bytes(b"untouched")
    assert main(["pulse-check"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {
        "input": "synthetic", "cases": 22, "expected_hints": 10, "exact_hints": 10,
        "expected_silence": 12, "silent": 12, "failed_cases": [],
        "candidate": None, "shown": None, "helpful": None, "disruptive": None,
    }
    assert not captured.err
    assert "never-print-me" not in captured.out
    assert sorted(p.read_bytes() for p in tmp_path.iterdir()) == [b"untouched"] * 6


def test_replay_exit_status_marks_regressions_and_control_failures(monkeypatch, capsys):
    monkeypatch.setattr(pulse_check, "_isolated", lambda: {"failed_cases": ["late_import"]})
    assert main(["pulse-check"]) == 1
    assert json.loads(capsys.readouterr().out)["failed_cases"] == ["late_import"]

    def failed():
        raise subprocess.CalledProcessError(1, "private command", stderr="private content")

    monkeypatch.setattr(pulse_check, "_isolated", failed)
    assert main(["pulse-check"]) == 1
    captured = capsys.readouterr()
    assert not captured.out and "private" not in captured.err


def test_outcomes_are_aggregated_without_running_replay(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pulse_check, "_isolated", lambda: pytest.fail("mixed synthetic and observed data"))
    path = tmp_path / "private"
    path.write_text(json.dumps([
        dict(report_id="private-1", hint=True, candidate=True, shown=True, helpful=True, disruptive=None),
        dict(report_id="private-2", hint=False, candidate=None, shown=None, helpful=None, disruptive=None),
    ]))
    assert main(["pulse-check", "--outcomes", str(path)]) == 0
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert out["input"] == "supplied_outcomes"
    assert out["with_hint"]["helpful"]["rate"] == 1
    assert out["with_hint"]["disruptive"]["rate"] is None
    assert out["without_hint"]["shown"]["unknown"] == 1
    assert "private" not in captured.out and not captured.err


@pytest.mark.parametrize("data", [
    b"private", b"\xff", b"private" * 150000, b'{"chat":"private"}', b'[{"extra":"private"}]',
    b'[{"report_id":"private","hint":true,"hint":false,"candidate":true,"shown":true,'
    b'"helpful":true,"disruptive":false}]',
])
def test_bad_files_do_not_leak_identifiers_or_paths(tmp_path, capsys, data):
    path = tmp_path / "private"
    path.write_bytes(data)
    assert main(["pulse-check", "--outcomes", str(path)]) == 2
    assert main(["pulse-check", "--outcomes", str(tmp_path / "private-missing")]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "private" not in captured.err
