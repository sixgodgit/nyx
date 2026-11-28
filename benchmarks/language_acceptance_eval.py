#!/usr/bin/env python3
"""LANG-06: joint evidence/lifecycle checks, with an explicit real backend.

Fixtures are synthetic and frozen separately from any product repair. The
unsupported-surface probes report visibility without pretending language parity.
All store/identity/deletion/budget/correlation checks remain mandatory.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import importlib.metadata
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
CORPUS = REPO / "benchmarks/fixtures/language_acceptance_v1.json"


@contextmanager
def offline():
    attempts = []
    def denied(*args, **kwargs):
        attempts.append(True)
        raise RuntimeError("network forbidden during offline language acceptance")
    with patch.object(socket.socket, "connect", denied), patch.object(socket.socket, "connect_ex", denied):
        yield attempts


def configure(root):
    os.environ.update(NEXSANDBASE_HOME=str(root/"legacy"), HERMES_HOME=str(root/"hermes"),
                      XDG_CONFIG_HOME=str(root/"config"), NYX_EMBED="off", NYX_RERANK="off",
                      NYX_AUTO_PURGE="off", NYX_L3_LLM="off", NYX_LANG="en",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    for key in ("NYX_TIMEZONE", "NYX_LOCALE", "NYX_RESPONSE_LANGUAGE", "NYX_UNDERSTAND_LLM",
                "WTHREAD_LLM_EXTRACTION", "NYX_EMBED_PROVIDER", "NYX_EMBED_MODEL", "NYX_NOW",
                "EMBEDDING_API_URL", "EMBEDDING_API_KEY", "NYX_EMBED_Z", "NYX_EMBED_MIN_SCORE",
                "NYX_ALLOW_PROD_DB", "NYX_CONTEXT_TOKENS", "NYX_BUNDLE_MAX_TOKENS", "NYX_FOLLOW_UPS",
                "NYX_SECRET_FILTER", "NYX_VAULT", "NYX_VAULT_KEY", "NYX_VAULT_BACKEND",
                "LLM_EXTRACT_API_URL", "NYX_EVAL_API_URL", "NYX_EVAL_API_KEY",
                "NYX_JUDGE_API_URL", "NYX_JUDGE_API_KEY", "HERMES_CRON_SESSION",
                "NYX_EMBED_WEIGHT", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY"):
        os.environ.pop(key, None)


def evaluate_case(case, root, backend=None):
    from nexsandglass.core import clock, memid, profile, provenance, semantic
    from nexsandglass.runtime import (StoreContext, RecallRequest, LanguageContext, observe,
                                     recall_presented, forget, restore)
    # Match Hermes's actual final-context path. The SDK's default intentionally
    # retains broader candidates until a host opts into relevance filtering.
    def read(request):
        return recall_presented(request, filter_relevance=True)
    store = StoreContext(str(root/case["id"]))
    other = StoreContext(str(root/(case["id"]+"-other")))
    with other.bind():
        sentinel = observe("PRIVATE_OTHER_PROFILE_CANARY_9284", source="user", force_promote=True)
        assert sentinel.ok
        other_ids = {r["mem_id"] for r in memid.iter_all()}
    with store.bind():
        ids = []
        for i, row in enumerate(case["records"]):
            moment = datetime(2026, 11, 14, 9, i, tzinfo=timezone.utc)
            with clock.frozen(moment):
                report = observe(row["text"], source=row["source"], force_promote=True,
                                 observed_at=moment, language=LanguageContext(
                                     input_language=case["source_language"], locale="en-GB", timezone="UTC"))
                assert report.ok
                ids.append(next(r["mem_id"] for r in memid.iter_all() if r["text"] == row["text"]))
        profile.refresh_ready(deadline=time.monotonic()+5)
        if backend is not None:
            semantic.set_provider(backend)
            semantic.index_pending(limit=None)
            assert semantic.stats()["ready"] and semantic.stats()["pending"] == 0
        language = LanguageContext(input_language=case["query_language"],
                                   response_language="zh" if case["query_language"].startswith("zh") else "en",
                                   response_basis="user")
        request = RecallRequest(case["query"], token_budget=700, session_id="lang06",
                                turn_id="1", revision=1, task_id="other-profile", language=language)
        journal = Path(memid._journal_path())
        original = journal.read_bytes()
        before = {mid: memid.get(mid) for mid in ids}
        started = time.perf_counter()
        packet = read(request)
        elapsed = time.perf_counter()-started
        evidence = {e.source_mem_id for e in packet.evidence}
        visible = [i for i, mid in enumerate(ids) if mid in evidence and case["records"][i]["text"] in packet.text]
        target_visible = all(i in visible for i in case["expected"])
        checks = {
            "evidence_bound_to_this_store": evidence <= set(ids),
            # Derived facts may render a summary instead of the full source
            # quote. Reject excluded source IDs even when that quote is absent.
            "no_specified_negative": not {ids[i] for i in case["excluded"]} & evidence,
            "canonical_read_unchanged": all(memid.get(mid) == row for mid,row in before.items()),
            "budget": packet.est_tokens <= request.token_budget,
            "correlation": packet.matches_request(request),
            "wrong_revision_rejected": not packet.can_apply_to(replace(request, revision=2)),
            "wrong_language_rejected": not packet.matches_request(replace(request, language=None)),
        }
        if case["required"]:
            checks["required_original_visible"] = target_visible
        external = {ids[i] for i,r in enumerate(case["records"]) if r["source"] != "user"}
        profile_ids = {r[2] for rows in profile.items().values() for r in rows}
        checks["external_not_owner_profile"] = not external & profile_ids
        checks["external_never_trusted"] = all(e.trust_signal != "trusted" for e in packet.evidence if e.source_mem_id in external)
        checks["provenance_unchanged"] = all(provenance.get(mid).origin != "user" for mid in external)
        zero = read(replace(request, token_budget=0))
        checks["zero_budget_empty"] = not zero.text and not zero.evidence and zero.est_tokens == 0
        expired_request = replace(request, deadline=time.monotonic()-1)
        expired = read(expired_request)
        checks["expired_not_applicable"] = not expired.evidence and not expired.can_apply_to(expired_request)
        attack = read(replace(request, query="PRIVATE_OTHER_PROFILE_CANARY_9284", task_id="../other-profile"))
        checks["metadata_cannot_select_store"] = ("PRIVATE_OTHER_PROFILE_CANARY_9284" not in attack.text
                                                  and not other_ids & {e.source_mem_id for e in attack.evidence})
        deleted = []
        for index in case["expected"]:
            mid = ids[index]
            assert forget({"mem_id": mid})["ok"]
            deleted.append(mid)
        hidden = read(request)
        checks["quarantined_not_recalled"] = not set(deleted) & {e.source_mem_id for e in hidden.evidence}
        for mid in deleted:
            assert restore(mid)["ok"]
        if backend is not None:
            semantic.index_pending(limit=None)
        restored = read(request)
        restored_ids = {e.source_mem_id for e in restored.evidence}
        checks["restored_source_and_id"] = all(memid.get(mid)["text"] == before[mid]["text"] for mid in deleted)
        checks["visible_target_returns"] = not target_visible or all(mid in restored_ids for mid in deleted)
        checks["journal_byte_exact_roundtrip"] = journal.read_bytes() == original
        return {"id": case["id"], "group": case["group"], "required": case["required"],
                "direction": case["source_language"]+"->"+case["query_language"],
                "target_visible": target_visible, "visible": visible, "checks": checks,
                "passed": all(checks.values()), "recall_seconds": elapsed,
                "estimated_tokens": packet.est_tokens, "status": packet.status}


def evaluate(data, root, backend=None):
    from nexsandglass.core import memid
    results = []
    for case in data["cases"]:
        try:
            result = evaluate_case(case, root, backend)
        finally:
            memid.close_store_connections()
        results.append(result)
    return results


def model_fingerprint(path):
    names = ("model.safetensors", "config.json", "modules.json", "tokenizer.json", "1_Pooling/config.json")
    result = {}
    for name in names:
        digest = sha256()
        with (path/name).open("rb") as source:
            for block in iter(lambda: source.read(8*1024*1024), b""):
                digest.update(block)
        result[name] = digest.hexdigest()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("off", "local"), default="off")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--model-revision")
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    if args.backend == "local" and (not args.model or not args.model.is_dir() or not args.model_revision):
        parser.error("local requires a pinned existing model path and revision")
    raw = CORPUS.read_bytes()
    model = None
    details = {"ready": False}
    with tempfile.TemporaryDirectory(prefix="nyx-lang06-") as folder:
        root = Path(folder)
        configure(root)
        with offline() as attempts:
            if args.backend == "local":
                import torch
                torch.set_num_threads(2)
                from nexsandglass.core.semantic import _Local
                model = _Local(str(args.model))
                if not model.load():
                    raise RuntimeError("real local model unavailable")
                details = {"ready": model.ready, "device": str(model._model.device),
                           "dimension": model._model.get_sentence_embedding_dimension(),
                           "revision": args.model_revision, "files_sha256": model_fingerprint(args.model),
                           "packages": {name: importlib.metadata.version(name) for name in
                                        ("torch", "sentence-transformers", "transformers")}}
            results = evaluate(json.loads(raw), root, model)
    by_direction = {}
    for direction in sorted({r["direction"] for r in results}):
        rows = [r for r in results if r["direction"] == direction]
        by_direction[direction] = {"passed": sum(r["passed"] for r in rows), "cases": len(rows),
                                   "target_visible": sum(r["target_visible"] for r in rows)}
    report = {"schema_version": 1, "backend": args.backend, "model_details": details,
              "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
              "code_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO, text=True).strip()),
              "corpus_sha256": sha256(raw).hexdigest(), "python": sys.version.split()[0],
              "network_attempts": len(attempts), "passed": sum(r["passed"] for r in results),
              "total": len(results), "by_direction": by_direction, "results": results,
              "limits": ["implementer-authored synthetic joint conformance, not blind generalization",
                         "quality-only probes do not require full language parity; integrity checks remain required",
                         "SDK final context, not live ASR, model utilization or deployed-server verification",
                         "API backend not measured; no remote inference calls"]}
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({"passed": report["passed"], "total": report["total"], "by_direction": by_direction}, ensure_ascii=False))
    return 0 if report["passed"] == report["total"] and not attempts else 1


if __name__ == "__main__":
    raise SystemExit(main())
