"""LANG-06 real Hermes MemoryManager and Conduit router, in disposable homes.

Only host configuration/builtin-memory reads are fixtures. Provider discovery,
manager hooks, tools, HTTP endpoints and Nyx storage/rendering are real. This
does not exercise Dashboard authentication, audio or an answer model.
"""
from __future__ import annotations

import argparse
from hashlib import sha1, sha256
import importlib.metadata as md
import importlib.util
import inspect
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
CASES = json.loads((REPO/"benchmarks/fixtures/language_acceptance_v1.json").read_text())["cases"]
CASES = [case for case in CASES if case["group"] == "health"]


def revision(path):
    return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()


def dirty(path):
    return bool(subprocess.check_output(["git", "-C", str(path), "status", "--porcelain"], text=True).strip())


def source_matches_head(path):
    # Some upstream blobs contain CRLF despite their own text/eol=lf rule.
    # Compare raw blobs, allowing only Git-declared PowerShell CRLF checkout.
    # Status alone calls an untouched clone dirty for the upstream YAML blob.
    tree = subprocess.check_output(["git", "-C", str(path), "ls-tree", "-rz", "HEAD"])
    if subprocess.check_output(["git", "-C", str(path), "ls-files", "--others", "--exclude-standard"]):
        return False
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, kind, digest = metadata.split()
        if kind != b"blob":
            return False
        file = path/os.fsdecode(name)
        try:
            raw = os.fsencode(os.readlink(file)) if mode == b"120000" else file.read_bytes()
        except OSError:
            return False
        def blob_hash(value):
            return sha1(b"blob " + str(len(value)).encode() + b"\0" + value).hexdigest()
        if blob_hash(raw) != digest.decode():
            attribute = subprocess.check_output(["git", "-C", str(path), "check-attr", "-z", "eol", "--", os.fsdecode(name)])
            if not (file.suffix == ".ps1" and attribute.endswith(b"\0crlf\0")
                    and blob_hash(raw.replace(b"\r\n", b"\n")) == digest.decode()):
                return False
    return True


def run_case(case, root):
    from benchmarks.language_acceptance_eval import configure
    configure(root)
    home, data = root/"hermes", root/"memory"
    home.mkdir()
    os.environ["HERMES_HOME"] = str(home)
    os.environ.pop("NEXSANDBASE_HOME", None)
    os.environ.pop("NYX_OWNER_IDS", None)
    hermes, conduit = Path(os.environ["HERMES_AGENT_SRC"]), Path(os.environ["CONDUIT_NOTIFIER_SRC"])
    sys.path.insert(1, str(hermes))
    response = "zh" if case["query_language"] in ("zh", "mixed") else "en"
    (home/"nyx.json").write_text(json.dumps({"data_dir": str(data), "owner_ids": "tg:42",
        "response_language": response, "lang": "en", "context_tokens": 2400,
        "semantic": "off", "auto_purge": "off", "locale": "en-GB", "timezone": "UTC"}))
    (home/"config.yaml").write_text("memory:\n  provider: nyx\n")
    import plugins.memory as pm
    from agent.memory_manager import MemoryManager
    provider = pm._load_provider_from_entry_point(
        md.EntryPoint(name="nyx", value="nexsandglass_hermes", group=pm.ENTRY_POINTS_GROUP), register_skills=False)
    # Let the real entry point apply nyx.json before core fixes import-time paths.
    from nexsandglass.core import clock, memid
    from nexsandglass.runtime import StoreContext
    clock.set_global("2026-11-14 12:00:00")
    manager = MemoryManager()
    manager.add_provider(provider)
    manager.initialize_all(case["id"], platform="cli", agent_context="primary")
    api, client = None, None
    try:
        for i, record in enumerate(case["records"]):
            manager.on_turn_start(i+1, record["text"], author_id="tg:42", author_name="Owner", author_is_bot=False)
            manager.sync_all(record["text"], "", session_id=case["id"],
                             turn_author={"id": "tg:42", "name": "Owner", "is_bot": False})
        assert manager.flush_pending(timeout=30), "Hermes write queue did not flush"
        store = StoreContext(str(data))
        with store.bind():
            target = next(r["mem_id"] for r in memid.iter_all() if r["text"] == case["records"][0]["text"])
        quote = case["records"][0]["text"]
        journal = data/"sandglass.txt"
        original = journal.read_bytes()
        system = manager.build_system_prompt()
        text = manager.prefetch_all(case["query"], session_id=case["id"])
        trace = provider.context_trace("hermes_prefetch")
        checks = {"real_hermes_module": Path(inspect.getfile(MemoryManager)).resolve().is_relative_to(hermes.resolve()),
                  "hermes_system_original": quote in system,
                  "hermes_prefetch_original": quote in text,
                  "hermes_source_trace": target in trace["evidence_ids"],
                  "hermes_budget": trace["rendered_tokens"] + trace["reserved_tokens"] <= 2400,
                  "delivery_not_invented": trace["sent"] is None and trace["applied"] is None}
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        spec = importlib.util.spec_from_file_location("nyx_lang06_conduit", conduit/"dashboard/plugin_api.py")
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        api.memory._hermes_memory_config = lambda: {"memory": {"provider": "nyx"}}
        api.memory._hermes_builtin_memory = lambda config: ""
        api.memory._memory_provider_init_kwargs = lambda: {
            "platform": "conduit_voice", "hermes_home": str(home), "agent_context": "primary"}
        api.memory._memory_providers = api.memory._MemoryProviders()
        app = FastAPI()
        app.include_router(api.router, prefix="/api/plugins/conduit_push")
        client = TestClient(app)
        context = client.get("/api/plugins/conduit_push/memory/context")
        recalled = client.post("/api/plugins/conduit_push/memory/recall", json={"query": case["query"]})
        checks["http_context_original"] = context.status_code == 200 and quote in context.json().get("context", "")
        checks["http_recall_original"] = recalled.status_code == 200 and quote in recalled.json().get("results", "")
        hint = "首选回答语言：zh" if response == "zh" else "Preferred answer language: en"
        checks["explicit_frame_in_http"] = hint in context.json().get("context", "") and hint in recalled.json().get("results", "")
        entry = next(iter(api.memory._memory_providers._entries.values()))
        voice_trace = entry.provider.context_trace("conduit_voice")
        checks["http_context_source_and_digest"] = (target in voice_trace["evidence_ids"]
            and voice_trace["text_sha256"] == sha256(context.json().get("context", "").encode()).hexdigest())
        checks["http_delivery_not_invented"] = voice_trace["sent"] is None and voice_trace["applied"] is None
        preview = json.loads(manager.handle_tool_call("nyx_forget", {"mem_id": target}))
        checks["real_tool_preview"] = preview.get("status") == "preview" and preview.get("would_forget") == 1
        forgotten = json.loads(manager.handle_tool_call("nyx_forget", {"mem_id": target, "confirm": True}))
        checks["real_tool_quarantine"] = forgotten.get("status") == "quarantined" and forgotten.get("recoverable")
        checks["hermes_drop_after_forget"] = quote not in manager.build_system_prompt() and quote not in manager.prefetch_all(case["query"], session_id=case["id"])
        checks["http_drop_after_forget"] = (quote not in client.get("/api/plugins/conduit_push/memory/context").json().get("context", "")
            and quote not in client.post("/api/plugins/conduit_push/memory/recall", json={"query": case["query"]}).json().get("results", ""))
        restored = json.loads(manager.handle_tool_call("nyx_restore", {"mem_id": target}))
        checks["real_tool_restore"] = bool(restored.get("ok"))
        checks["hermes_restored"] = quote in manager.build_system_prompt() and quote in manager.prefetch_all(case["query"], session_id=case["id"])
        checks["http_restored"] = (quote in client.get("/api/plugins/conduit_push/memory/context").json().get("context", "")
            and quote in client.post("/api/plugins/conduit_push/memory/recall", json={"query": case["query"]}).json().get("results", ""))
        checks["journal_byte_exact"] = journal.read_bytes() == original
        with store.bind():
            checks["canonical_id_and_text_retained"] = memid.get(target)["text"] == quote
        return {"id": case["id"], "direction": case["source_language"]+"->"+case["query_language"],
                "checks": checks, "passed": all(checks.values()), "response_language": response,
                "hermes_commit": revision(hermes), "conduit_commit": revision(conduit),
                "hermes_dirty": dirty(hermes), "conduit_dirty": dirty(conduit),
                "hermes_source_matches_head": source_matches_head(hermes),
                "conduit_source_matches_head": source_matches_head(conduit)}
    finally:
        if api is not None:
            api.memory._memory_providers.clear()
        if client is not None:
            client.close()
        manager.shutdown_all()
        memid.close_store_connections()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=[c["id"] for c in CASES])
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    if args.case:
        try:
            with tempfile.TemporaryDirectory(prefix="nyx-lang06-host-") as folder:
                result = run_case(next(c for c in CASES if c["id"] == args.case), Path(folder))
        except Exception as error:
            result = {"id": args.case, "passed": False, "error": type(error).__name__, "detail": str(error)[:500]}
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
        return 0 if result["passed"] else 1
    results = []
    with tempfile.TemporaryDirectory(prefix="nyx-lang06-host-results-") as folder:
        for case in CASES:
            output = Path(folder)/(case["id"]+".json")
            process = subprocess.run([sys.executable, __file__, "--case", case["id"], "--json", str(output)],
                                     capture_output=True, text=True, timeout=120)
            result = json.loads(output.read_text()) if output.exists() else {
                "id": case["id"], "passed": False, "error": "missing_child_result"}
            if process.returncode:
                result["passed"] = False
            results.append(result)
    report = {"schema_version": 1, "source_commit": revision(REPO),
              "code_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO, text=True).strip()),
              "corpus_sha256": sha256((REPO/"benchmarks/fixtures/language_acceptance_v1.json").read_bytes()).hexdigest(),
              "passed": sum(r["passed"] for r in results), "total": len(results), "results": results,
              "python": sys.version.split()[0],
              "limits": ["real source modules and in-process HTTP with disposable configuration",
                         "no Dashboard authentication, live audio, deployed user server or answer model",
                         "context generated/observed at host endpoints; model use remains unknown"]}
    args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({"passed": report["passed"], "total": report["total"], "failures": [r for r in results if not r["passed"]]}, ensure_ascii=False))
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
