#!/usr/bin/env python3
"""M2-05 offline scoring of final host traces and independent turn labels.

Only aggregate counts and timing statistics leave the evaluator. The built-in
examples test scoring semantics and do not exercise a model or speech recognizer.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

FIXTURE = Path(__file__).with_name("fixtures") / "m205_interactions_v1.json"


def _id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError("invalid identifier")
    return value


def _ids(values):
    if not isinstance(values, (tuple, list)):
        raise ValueError("expected an array of evidence IDs")
    result = {_id(value) for value in values}
    if len(result) != len(values):
        raise ValueError("duplicate evidence ID")
    return result


def _flag(row, name):
    value = row.get(name)
    if value is not None and type(value) is not bool:
        raise ValueError("expected true, false or null")
    return value


def _rate(values):
    observed = sum(v is not None for v in values)
    positive = sum(v is True for v in values)
    return dict(positive=positive, observed=observed, unknown=len(values) - observed,
                rate=positive / observed if observed else None)


def evaluate(rows):
    """Score one final trace per turn. Reject inconsistent or repeated labels."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty array of turns")
    observations = {name: [] for name in (
        "queued", "sent", "applied", "model_used", "required_visible", "required_used",
        "stale_use", "unrelated_injection", "late_application", "followup_asked",
        "disruptive_followup", "asr_error")}
    requests, turns, latencies = set(), set(), []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("trace"), dict):
            raise ValueError("missing trace")
        trace = row["trace"]
        if trace.get("channel") == "hermes_retrieval":
            raise ValueError("use the final host trace")
        request = _id(trace.get("request_id"))
        if request in requests:
            raise ValueError("duplicate request")
        requests.add(request)
        if trace.get("session_id") is not None and trace.get("turn_id") is not None:
            turn = (_id(trace["session_id"]), _id(trace["turn_id"]), _id(trace.get("channel")))
            if turn in turns:
                raise ValueError("use only the final revision of each turn")
            turns.add(turn)

        selected = _ids(trace.get("evidence_ids"))
        required = _ids(row.get("required_ids"))
        relevant = _ids(row.get("relevant_ids"))
        stale = _ids(row.get("stale_ids"))
        if not required <= relevant or relevant & stale:
            raise ValueError("inconsistent evidence labels")

        queued, sent, applied, model = (_flag(trace, key) for key in ("queued", "sent", "applied", "model_used"))
        if (queued or sent) and (trace.get("status") in ("expired", "empty", "error")
                                 or (trace.get("channel") == "conduit_voice_recall" and not selected)):
            raise ValueError("no deliverable context")
        if (sent and queued is False) or (applied and not sent):
            raise ValueError("inconsistent transport confirmation")
        used = trace.get("used_evidence_ids")
        if used is not None:
            used = _ids(used)
            if not applied or not used <= selected or model is not bool(used):
                raise ValueError("inconsistent evidence assessment")
        elif model is not None:
            raise ValueError("missing evidence assessment")

        asked, disruptive = _flag(row, "followup_asked"), _flag(row, "disruptive")
        if disruptive is not None and not asked:
            raise ValueError("assess disruption only for an observed follow-up")
        late, latency = _flag(row, "late"), row.get("latency_ms")
        if not applied and (late is not None or latency is not None):
            raise ValueError("timing requires confirmed application")
        if latency is not None:
            if type(latency) not in (int, float) or not 0 <= latency < math.inf:
                raise ValueError("invalid latency")
            latencies.append(latency)

        for name, value in (("queued", queued), ("sent", sent), ("applied", applied),
                            ("model_used", model), ("followup_asked", asked),
                            ("asr_error", _flag(row, "asr_error"))):
            observations[name].append(value)
        if required:
            observations["required_visible"].append(applied and required <= selected)
            observations["required_used"].append(None if used is None else required <= used)
        if stale:
            observations["stale_use"].append(None if used is None else bool(used & stale))
        observations["unrelated_injection"].append(applied and bool(selected - relevant))
        if applied:
            observations["late_application"].append(late)
        if asked:
            observations["disruptive_followup"].append(disruptive)

    latencies.sort()
    rates = {name: _rate(values) for name, values in observations.items()}
    return {
        "schema_version": 1,
        "turns": len(rows),
        "rates": rates,
        "latency_ms": {
            "observed": len(latencies),
            "unknown": rates["applied"]["positive"] - len(latencies),
            **{f"p{p}": latencies[math.ceil(p * len(latencies) / 100) - 1] if latencies else None
               for p in (50, 95)},
        },
    }


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Local JSON array of labeled final turns")
    parser.add_argument("--json", type=Path, help="Write aggregate JSON here instead of stdout")
    args = parser.parse_args(argv)
    try:
        path = args.input or FIXTURE
        rows = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
        report = evaluate(rows)
        report["source"] = "synthetic" if path.resolve() == FIXTURE.resolve() else "supplied_labels"
        data = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.json:
            if path.resolve() == args.json.resolve():
                parser.error("choose a separate output file")
            args.json.write_text(data, encoding="utf-8")
        else:
            print(data, end="")
    except (OSError, ValueError, RecursionError):
        parser.error("could not read, validate or write the labeled evaluation")


if __name__ == "__main__":
    main()
