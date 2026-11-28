"""Report-parser fault injection, not substitute embedding/quality measurements."""
from copy import deepcopy
import json

import pytest

from benchmarks.language_acceptance_gate import POLICY, REPORTS, evaluate, fixture

SOURCE = "a" * 40


@pytest.fixture
def reports(tmp_path):
    policy = json.loads(POLICY.read_text())
    corpora = {name: json.loads(fixture(name).read_text()) for name in set(REPORTS.values())}
    for name, corpus in REPORTS.items():
        report = {"schema_version": 1, "source_commit": SOURCE, "code_dirty": False,
                  "corpus_sha256": policy["corpus_sha256"][corpus]}
        if name == "language":
            rows = [dict(id=c["id"], direction=c["source_language"]+"->"+c["query_language"],
                         classification_correct=1, classification_total=1, recall_visible=1,
                         profile_visible=1, profile_expected=1, stale_profile=0)
                    for g in corpora[corpus]["groups"] for c in g["cases"]]
            report["slot_pairs"] = [{"correct": True}] * 4
        elif name == "time":
            rows = [{"id": c["id"], "passed": True} for section in ("time", "profile", "events")
                    for c in corpora[corpus][section]]
        else:
            rows = []
            for c in corpora[corpus]["cases"]:
                if name == "hosts" and c["group"] != "health":
                    continue
                row = {"id": c["id"], "passed": True}
                if name == "presentation":
                    row.update(canonical_unchanged=True, evidence_unchanged=True)
                elif name.startswith("recall-"):
                    row.update(kind=c["kind"], hits=len(c["expected"]), forbidden=0)
                elif name.startswith("joint-"):
                    keys = policy["joint_checks"] + (["required_original_visible"] if c["required"] else [])
                    row.update(checks={k: True for k in keys}, visible=c["expected"], target_visible=True,
                               required=c["required"], direction=c["source_language"]+"->"+c["query_language"])
                elif name == "hosts":
                    row["checks"] = {k: True for k in policy["host_checks"]}
                    for host, commit in policy["hosts"].items():
                        row.update({host+"_commit": commit, host+"_dirty": False, host+"_source_matches_head": True})
                rows.append(row)
        report["results"] = rows
        if name.startswith(("joint-", "recall-")):
            report.update(backend=name.split("-")[1], network_attempts=0, external_inference_requests=0,
                          model_details=deepcopy(policy["model"]), model_revision=policy["model"]["revision"])
        (tmp_path/(name+".json")).write_text(json.dumps(report))
    return tmp_path


def test_complete_report_contract_allows_only_scoped_work(reports):
    result = evaluate(reports, SOURCE)
    assert result["status"] == "pass_scoped"
    assert result["allowed_scope"] and result["unmeasured"]


@pytest.mark.parametrize("report,path,value", [
    ("joint-local", ["model_details", "ready"], False),
    ("joint-local", ["model_details", "files_sha256"], {}),
    ("joint-local", ["network_attempts"], 1),
    ("joint-off", ["results", 0, "checks", "quarantined_not_recalled"], False),
    ("joint-off", ["results", 0, "visible"], [0, 1]),
    ("joint-off", ["results", 0, "direction"], "unknown"),
    ("hosts", ["results", 0, "hermes_source_matches_head"], False),
    ("hosts", ["results", 0, "checks"], {}),
    ("presentation", ["code_dirty"], True),
    ("time", ["source_commit"], "b"*40),
    ("language", ["corpus_sha256"], "c"*64),
    ("recall-local", ["results", 0, "forbidden"], 1),
])
def test_corrupt_or_incomplete_evidence_blocks_next_stage(reports, report, path, value):
    file = reports/(report+".json")
    data = json.loads(file.read_text())
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    file.write_text(json.dumps(data))
    result = evaluate(reports, SOURCE)
    assert result["status"] == "fail" and result["failures"]
    assert not result["allowed_scope"]


def test_missing_real_backend_report_cannot_pass(reports):
    (reports/"joint-local.json").unlink()
    assert evaluate(reports, SOURCE)["status"] == "fail"


def test_duplicate_cases_cannot_stand_in_for_a_missing_direction(reports):
    path = reports/"joint-off.json"
    data = json.loads(path.read_text())
    data["results"][1] = data["results"][0]
    path.write_text(json.dumps(data))
    assert evaluate(reports, SOURCE)["status"] == "fail"


def test_malformed_report_is_a_failure(reports):
    (reports/"hosts.json").write_text('{"passed": 5}')
    assert evaluate(reports, SOURCE)["status"] == "fail"
