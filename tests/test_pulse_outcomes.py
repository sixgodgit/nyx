"""M2-06. Missing observations never count as a rejection or as feedback."""
import json

import pytest

from nexsandglass.pulse_outcomes import score


def _report(key="local-private", **values):
    return {"report_id": key, "hint": True, "candidate": None, "shown": None,
            "helpful": None, "disruptive": None, **values}


def test_groups_and_independent_feedback_denominators():
    rows = [
        _report("a", candidate=True, shown=True, helpful=True, disruptive=False),
        _report("b", candidate=None, shown=True, disruptive=True),
        _report("c", candidate=True, shown=False),
        _report("d", candidate=False, shown=None),
        _report("e", hint=False, candidate=True, shown=True, helpful=False),
    ]
    baseline = json.dumps(rows)
    assert score(rows) == {
        "with_hint": {
            "reports": 4,
            "candidate": {"yes": 2, "known": 3, "unknown": 1, "rate": 2 / 3},
            "shown": {"yes": 2, "known": 3, "unknown": 1, "rate": 2 / 3},
            "helpful": {"yes": 1, "known": 1, "unknown": 1, "rate": 1.0},
            "disruptive": {"yes": 1, "known": 2, "unknown": 0, "rate": 0.5},
        },
        "without_hint": {
            "reports": 1,
            "candidate": {"yes": 1, "known": 1, "unknown": 0, "rate": 1.0},
            "shown": {"yes": 1, "known": 1, "unknown": 0, "rate": 1.0},
            "helpful": {"yes": 0, "known": 1, "unknown": 0, "rate": 0.0},
            "disruptive": {"yes": 0, "known": 0, "unknown": 1, "rate": None},
        },
    }
    assert json.dumps(rows) == baseline


def test_no_display_no_feedback_denominator_or_identifiers():
    result = score([_report()])
    assert "local-private" not in json.dumps(result)
    assert result["with_hint"]["shown"]["unknown"] == 1
    assert result["with_hint"]["helpful"]["unknown"] == 0
    assert result["without_hint"]["reports"] == 0
    assert result["without_hint"] == score([])["with_hint"]
    for group in result.values():
        for key in ("candidate", "shown", "helpful", "disruptive"):
            assert group[key]["rate"] is None


@pytest.mark.parametrize("rows", [
    None, _report(), [None], [{}], [_report(**{"local-private-field": "local-private-value"})],
    [_report(), _report(hint=False)], [_report(key=1)], [_report(key="")], [_report(key=" ")],
    [_report(key="local-private\n")], [_report(hint=1)], [_report(hint=None)],
    [_report(candidate=1)], [_report(shown=0)], [_report(shown=True, helpful="local-private")],
    [_report(shown=True, disruptive=[])], [_report(candidate=False, shown=True)],
    [_report(shown=False, helpful=False)], [_report(shown=None, disruptive=True)],
])
def test_invalid_or_contradictory_reports_rejected_without_echo(rows):
    with pytest.raises(ValueError) as error:
        score(rows)
    assert "local-private" not in str(error.value)
