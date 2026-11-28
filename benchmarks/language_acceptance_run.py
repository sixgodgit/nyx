#!/usr/bin/env python3
"""Run the frozen LANG-06 cohort from a clean checkout; keep outputs outside it."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

from language_acceptance_gate import REPO, evaluate
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--model-revision", required=True)
    parser.add_argument("--model-python", type=Path, required=True)
    parser.add_argument("--host-python", type=Path, default=Path(sys.executable))
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(REPO.resolve()):
        parser.error("output must be outside the source checkout")
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO, text=True).strip():
        parser.error("freeze a clean source commit before measuring")
    for name in ("HERMES_AGENT_SRC", "CONDUIT_NOTIFIER_SRC"):
        if not os.environ.get(name):
            parser.error(f"{name} must point to the real pinned source checkout")
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    model = ["--backend", "local", "--model", str(args.model), "--model-revision", args.model_revision]
    jobs = [
        ("language", sys.executable, "benchmarks/language_eval.py", ["--corpus", "benchmarks/fixtures/language_v1.json", "--split", "all"]),
        ("time", sys.executable, "benchmarks/language_time_eval.py", []),
        ("presentation", sys.executable, "benchmarks/language_presentation_eval.py", []),
        ("recall-off", sys.executable, "benchmarks/language_recall_eval.py", ["--backend", "off"]),
        ("recall-local", args.model_python, "benchmarks/language_recall_eval.py", model),
        ("joint-off", sys.executable, "benchmarks/language_acceptance_eval.py", ["--backend", "off"]),
        ("joint-local", args.model_python, "benchmarks/language_acceptance_eval.py", model),
        ("hosts", args.host_python, "tests/integration/language_host_check.py", []),
    ]
    for name, python, script, options in jobs:
        print(f"Running {name}", flush=True)
        with (output/(name+".log")).open("w") as log:
            result = subprocess.run([str(python), script, *options, "--json", str(output/(name+".json"))],
                                    cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=900)
        if result.returncode:
            raise SystemExit(f"{name} failed: inspect {output/(name+'.log')}")
    result = evaluate(output, source)
    (output/"gate.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({"status": result["status"], "failures": result["failures"]}))
    return 0 if result["status"] == "pass_scoped" else 1


if __name__ == "__main__":
    raise SystemExit(main())
