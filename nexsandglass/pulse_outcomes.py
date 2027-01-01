"""Aggregate independently observed Pulse outcomes without retaining report IDs."""
from __future__ import annotations

_FEEDBACK = ("helpful", "disruptive")
_OUTCOMES = ("candidate", "shown", *_FEEDBACK)
_FIELDS = {"report_id", "hint", *_OUTCOMES}


def _group() -> dict:
    return {"reports": 0, **{key: {"yes": 0, "known": 0, "unknown": 0} for key in _OUTCOMES}}


def score(rows: list[dict]) -> dict:
    """Compare reports with and without a hint. Rates use known labels only.

    Candidate and display have independent observations. A confirmed display
    makes a report eligible for feedback even if its candidate log is missing.
    """
    if type(rows) is not list:
        raise ValueError("Expected an array of Pulse reports")
    groups = {"with_hint": _group(), "without_hint": _group()}
    seen = set()
    for pos, row in enumerate(rows, start=1):
        # Error messages identify the row by position without echoing any input.
        if type(row) is not dict or row.keys() != _FIELDS:
            raise ValueError(f"Report {pos} must have exactly the six outcome fields")
        key = row["report_id"]
        if type(key) is not str or not key or key.strip() != key or not key.isprintable():
            raise ValueError(f"Report {pos} requires a printable local ID")
        if key in seen:
            raise ValueError(f"Duplicate report at row {pos}")
        seen.add(key)
        if type(row["hint"]) is not bool:
            raise ValueError(f"Report {pos} requires a boolean hint")
        if any(row[k] is not None and type(row[k]) is not bool for k in _OUTCOMES):
            raise ValueError(f"Report {pos} outcomes must be booleans or null")
        if row["shown"] is True and row["candidate"] is False:
            raise ValueError(f"Report {pos} cannot show a rejected candidate")
        if row["shown"] is not True and any(row[k] is not None for k in _FEEDBACK):
            raise ValueError(f"Report {pos} requires a confirmed display before feedback")

        group = groups["with_hint" if row["hint"] else "without_hint"]
        group["reports"] += 1
        for field in _OUTCOMES:
            if field in _FEEDBACK and row["shown"] is not True:
                continue
            metric = group[field]
            if row[field] is None:
                metric["unknown"] += 1
            else:
                metric["known"] += 1
                metric["yes"] += int(row[field])

    for group in groups.values():
        for field in _OUTCOMES:
            metric = group[field]
            metric["rate"] = metric["yes"] / metric["known"] if metric["known"] else None
    return groups
