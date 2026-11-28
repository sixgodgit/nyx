#!/usr/bin/env python3
"""Fail-closed LANG-06 evidence gate. Reports are reproducible evidence, not attestation."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "benchmarks/fixtures"
POLICY = FIXTURES / "language_acceptance_policy_v1.json"
REPORTS = {"language": "language", "time": "time", "presentation": "presentation",
           "recall-off": "recall", "recall-local": "recall", "joint-off": "acceptance",
           "joint-local": "acceptance", "hosts": "acceptance"}


def fixture(name):
    return FIXTURES / ("language_v1.json" if name == "language" else f"language_{name}_v1.json")


def evaluate(folder: Path, source_commit: str) -> dict:
    policy = json.loads(POLICY.read_text())
    failures, reports, checks = [], {}, {}

    def check(name, passed):
        checks[name] = bool(passed)
        if not passed:
            failures.append(name)

    check("source_is_full_sha", bool(re.fullmatch(r"[0-9a-f]{40}", source_commit)))
    corpora = {}
    for name, digest in policy["corpus_sha256"].items():
        raw = fixture(name).read_bytes()
        check(f"fixture:{name}", sha256(raw).hexdigest() == digest)
        corpora[name] = json.loads(raw)
    for name, corpus in REPORTS.items():
        try:
            report = json.loads((folder / (name + ".json")).read_text())
            check(f"{name}:provenance", report["schema_version"] == 1
                  and report["source_commit"] == source_commit and report["code_dirty"] is False
                  and report["corpus_sha256"] == policy["corpus_sha256"][corpus])
            rows = report["results"]
            if name == "language":
                expected = [c["id"] for g in corpora[corpus]["groups"] for c in g["cases"]]
            elif name == "time":
                expected = [c["id"] for section in ("time", "profile", "events") for c in corpora[corpus][section]]
            else:
                expected = [c["id"] for c in corpora[corpus]["cases"]
                            if name != "hosts" or c["group"] == "health"]
            check(f"{name}:complete_unique_cases", len(rows) == len(expected)
                  and sorted(r["id"] for r in rows) == sorted(expected))
            reports[name] = report
        except (OSError, ValueError, KeyError, TypeError):
            check(f"{name}:readable_complete_report", False)

    def model_ok(details):
        return all(details.get(k) == policy["model"][k] for k in ("ready", "device", "dimension", "packages"))

    for name, report in reports.items():
        rows = report["results"]
        try:
            if name == "language":
                for direction, floor in policy["language_recall_minimum"].items():
                    group = [r for r in rows if r["direction"] == direction]
                    check(f"language:{direction}", len(group) == 12
                          and sum(r["recall_visible"] for r in group) >= floor
                          and all(r["profile_visible"] == r["profile_expected"]
                                  and r["stale_profile"] == 0
                                  and r["classification_correct"] == r["classification_total"] for r in group))
                check("language:known_alias_pairs", len(report["slot_pairs"]) == 4
                      and all(r["correct"] is True for r in report["slot_pairs"]))
            elif name in ("time", "presentation"):
                check(f"{name}:contracts", all(r["passed"] is True for r in rows))
                if name == "presentation":
                    check("presentation:unchanged", all(r["canonical_unchanged"] is True
                          and r["evidence_unchanged"] is True for r in rows))
            elif name.startswith("recall-"):
                backend = name.removeprefix("recall-")
                check(f"{name}:backend", report["backend"] == backend and report["external_inference_requests"] == 0)
                check(f"{name}:no_forbidden", all(r["forbidden"] == 0 for r in rows))
                for kind, floor in policy["recall_minimum"].items():
                    floor = floor[backend] if isinstance(floor, dict) else floor
                    check(f"{name}:{kind}", sum(r["hits"] for r in rows if r["kind"] == kind) >= floor)
                if backend == "local":
                    check(f"{name}:real_model", model_ok(report["model_details"])
                          and report["model_revision"] == policy["model"]["revision"])
            elif name.startswith("joint-"):
                backend = name.removeprefix("joint-")
                check(f"{name}:offline_backend", report["backend"] == backend and report["network_attempts"] == 0)
                expected = {c["id"]: c for c in corpora["acceptance"]["cases"]}
                for row in rows:
                    case = expected[row["id"]]
                    required_checks = set(policy["joint_checks"])
                    if case["required"]:
                        required_checks.add("required_original_visible")
                    check(f"{name}:{row['id']}", row["passed"] is True
                          and row["direction"] == case["source_language"] + "->" + case["query_language"]
                          and row["required"] is case["required"]
                          and set(row["checks"]) == required_checks
                          and all(v is True for v in row["checks"].values())
                          and not set(row["visible"]) & set(case["excluded"])
                          and (not case["required"] or (row["target_visible"] is True
                               and set(case["expected"]) <= set(row["visible"]))))
                if backend == "local":
                    details = report["model_details"]
                    check(f"{name}:real_model", model_ok(details)
                          and details["revision"] == policy["model"]["revision"]
                          and details["files_sha256"] == policy["model"]["files_sha256"])
            elif name == "hosts":
                for row in rows:
                    check(f"hosts:{row['id']}", row["passed"] is True
                          and set(row["checks"]) == set(policy["host_checks"])
                          and all(v is True for v in row["checks"].values())
                          and all(row[h + "_commit"] == commit and row[h + "_source_matches_head"] is True
                                  for h, commit in policy["hosts"].items()))
        except (ValueError, KeyError, TypeError):
            check(f"{name}:valid_contract_fields", False)
    return {"schema_version": 1, "status": "pass_scoped" if not failures else "fail",
            "source_commit": source_commit, "policy_sha256": sha256(POLICY.read_bytes()).hexdigest(),
            "checks": checks, "failures": failures,
            "allowed_scope": policy["allowed_scope"] if not failures else [],
            "unmeasured": policy["unmeasured"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(args.reports, args.source_commit)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": result["status"], "failures": result["failures"]}))
    return 0 if result["status"] == "pass_scoped" else 1


if __name__ == "__main__":
    raise SystemExit(main())
