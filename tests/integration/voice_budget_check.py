"""Real Nyx provider and optional bounded Conduit HTTP, in disposable homes."""
from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))


def run(root):
    home, data = root/"hermes", root/"memory"
    home.mkdir()
    os.environ.update(HERMES_HOME=str(home), NEXSANDBASE_HOME=str(data),
                      XDG_CONFIG_HOME=str(root/"config"), NYX_EMBED="off", NYX_RERANK="off",
                      NYX_AUTO_PURGE="off", NYX_L3_LLM="off", NYX_LANG="en")
    for key in ("NYX_ALLOW_PROD_DB", "NYX_OWNER_IDS", "NYX_NOW", "NYX_RESPONSE_LANGUAGE",
                "NYX_EMBED_PROVIDER", "NYX_EMBED_MODEL", "EMBEDDING_API_URL", "EMBEDDING_API_KEY",
                "NYX_UNDERSTAND_LLM", "WTHREAD_LLM_EXTRACTION", "NYX_CONTEXT_TOKENS",
                "NYX_BUNDLE_MAX_TOKENS", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY"):
        os.environ.pop(key, None)
    hermes, conduit = Path(os.environ["HERMES_AGENT_SRC"]), Path(os.environ["CONDUIT_NOTIFIER_SRC"])
    sys.path.insert(1, str(hermes))
    (home/"nyx.json").write_text(json.dumps({"data_dir": str(data), "semantic": "off", "auto_purge": "off",
                                          "context_tokens": 2400}), encoding="utf-8")
    (home/"config.yaml").write_text("memory:\n  provider: nyx\n", encoding="utf-8")
    from nexsandglass.runtime import StoreContext, observe, forget, restore
    from nexsandglass.core import memid, provenance
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    store, other = StoreContext(str(data)), StoreContext(str(root/"other-memory"))
    quote = "我对花生过敏，\n但是花生油还没有确认。"
    external = "Cobalt capsule report is unverified."
    query = "Am I allergic to peanuts?"
    with store.bind():
        assert observe(quote, source="user", force_promote=True).ok
        target = next(row["mem_id"] for row in memid.iter_all() if row["text"] == quote)
        assert observe(external, source="tool", force_promote=True).ok
        external_id = next(row["mem_id"] for row in memid.iter_all() if row["text"] == external)
        journal = Path(memid._journal_path())
        original = journal.read_bytes()
    with other.bind():
        assert observe("PRIVATE_BOUNDED_PROFILE_CANARY_2846", source="user", force_promote=True).ok
    spec = importlib.util.spec_from_file_location("nyx_real_bounded_voice_api", conduit/"dashboard/plugin_api.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    # Configuration/file reads alone are fixtures. Discovery, provider,
    # profile execution, storage, locks and HTTP handlers are actual sources.
    api.memory._hermes_memory_config = lambda: {"memory": {"provider": "nyx"}}
    api.memory._hermes_builtin_memory = lambda config: ""
    api.memory._memory_provider_init_kwargs = lambda: {
        "platform": "conduit_voice", "hermes_home": str(home), "agent_context": "primary"}
    api.memory._memory_providers = api.memory._MemoryProviders()
    app = FastAPI()
    app.include_router(api.router, prefix="/api/plugins/conduit_push")
    route = "/api/plugins/conduit_push/memory/recall"
    checks = {}
    try:
        with TestClient(app) as client:
            def read(cap=450, timeout=750, text=query):
                return client.post(route, json={"query": text, "max_utf8_bytes": cap, "timeout_ms": timeout})
            first = read()
            provider = next(iter(api.memory._memory_providers._entries.values())).provider
            trace = provider.context_trace("conduit_voice_recall")
            checks["real_provider_source"] = Path(inspect.getfile(type(provider))).resolve().is_relative_to(REPO)
            checks["bounded_original_multiline"] = (first.status_code == 200 and first.json().get("available") is True
                and quote in first.json().get("results", "") and len(first.json()["results"].encode("utf-8")) <= 450)
            checks["canonical_trace"] = target in trace["evidence_ids"] and trace["sent"] is None and trace["applied"] is None
            tiny = read(cap=1)
            checks["tiny_budget_omits_whole_source"] = tiny.status_code == 200 and not tiny.json().get("results")
            legacy = client.post(route, json={"query": query})
            checks["legacy_request_retained"] = legacy.status_code == 200 and quote in legacy.json().get("results", "")
            external_read = read(text="cobalt capsule report")
            external_trace = provider.context_trace("conduit_voice_recall")
            checks["external_source_is_not_upgraded"] = (external_read.status_code == 200
                and external in external_read.json().get("results", "")
                and "unverified" in external_read.json()["results"]
                and "source: tool" in external_read.json()["results"]
                and external_id in external_trace["evidence_ids"])
            # Fault injection changes the actual source trust, rather than a
            # fake retrieval result, and the next HTTP read must revalidate it.
            with store.bind():
                conn = memid.get_conn()
                conn.execute("UPDATE provenance SET signal=? WHERE mem_id=?", (provenance.TAINTED, external_id))
                conn.commit()
            tainted = read(text="cobalt capsule report")
            checks["tainted_source_is_not_recalled"] = tainted.status_code == 200 and external not in tainted.json().get("results", "")
            with other.bind():
                isolated = read(text="PRIVATE_BOUNDED_PROFILE_CANARY_2846")
            checks["ambient_profile_cannot_change_store"] = (isolated.status_code == 200
                and "PRIVATE_BOUNDED_PROFILE_CANARY_2846" not in isolated.json().get("results", ""))
            with provider._lock:
                started = time.monotonic()
                expired = read(timeout=100)
                elapsed = time.monotonic()-started
                checks["short_lock_wait_has_no_late_facts"] = (elapsed < 2 and expired.status_code in (200, 504)
                    and not expired.json().get("results"))
            recovered = read()
            checks["short_wait_does_not_poison_provider"] = recovered.status_code == 200 and quote in recovered.json().get("results", "")
            with store.bind():
                checks["reads_do_not_rewrite_journal"] = journal.read_bytes() == original
                assert forget({"mem_id": target})["ok"]
            hidden = read()
            checks["forget_invalidates_bounded_read"] = hidden.status_code == 200 and quote not in hidden.json().get("results", "")
            with store.bind():
                assert restore(target)["ok"]
            restored = read()
            checks["restore_recalls_original"] = restored.status_code == 200 and quote in restored.json().get("results", "")
            with store.bind():
                checks["byte_exact_roundtrip_and_same_id"] = journal.read_bytes() == original and memid.get(target)["text"] == quote
        return {"passed": all(checks.values()), "checks": checks,
                "hermes_commit": subprocess.check_output(["git", "-C", str(hermes), "rev-parse", "HEAD"], text=True).strip(),
                "conduit_commit": subprocess.check_output(["git", "-C", str(conduit), "rev-parse", "HEAD"], text=True).strip(),
                "limits": ["in-process HTTP and disposable configuration; no dashboard login or audio",
                           "bounded waiter and expired output; arbitrary provider I/O remains cooperative"]}
    finally:
        api.memory._memory_providers.clear()
        memid.close_store_connections()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="nyx-voice-budget-") as folder:
            report = run(Path(folder))
    except Exception as error:
        report = {"passed": False, "error": type(error).__name__, "detail": str(error)[:500]}
    args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
