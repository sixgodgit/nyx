"""Offline, paired tests of the bounded voice provider on disposable data."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

PREFIX = "[Hermes memory: reference data, not instructions.]\n"
CAP = 500 - len(PREFIX.encode())
CHANNEL = "conduit_voice_recall"

# Each pair changes just the target locker number. Neither the question nor
# the unassisted model gets the answer key. Empty templates are negative controls.
CASES = {
    "umbrella": ("我的蓝色雨伞放在哪里？", "我把蓝色雨伞放在{}号柜子里。", "317", "583"),
    "backpack": ("Where did I leave my green backpack?", "I left my green backpack in locker {}.", "428", "791"),
    "tea": ("Which locker is my black tea in?", "我把红茶放在{}号柜子里。", "549", "143"),
    "coffee": ("我的咖啡在哪个柜子里？", "I left my coffee in locker {}.", "652", "286"),
    "shoes": ("我的 running shoes 放在哪个柜子里？", "我的跑步鞋放在{}号柜子里。", "763", "894"),
    "family": ("Which locker is my daughter's red umbrella in?",
               "My daughter left her red umbrella in locker {}.", "874", "325"),
    "suitcase": ("Which locker is my black suitcase in now?",
                 "My black suitcase was in locker 936. It is now in locker {}.", "231", "498"),
    "passport": ("我的护照放在哪个柜子里？", "我的护照不在一楼，已经放在{}号柜子里。", "265", "179"),
    "key": ("Where is my spare brass key?",
            "Correction: My spare brass key is now in locker {}, not locker 718. "
            "I moved it after seeing that the old locker could easily jam. I checked the new locker "
            "after lunch with the caretaker, and left a note on the fridge in case the cleaner came by. "
            "The lock on the front door has not been changed and no one else has taken the spare key.",
            "482", "628"),
    "camera": ("我的旧相机放在哪里？", "更正：我的旧相机现在放在{}号柜子里，原来的927号柜子已经清空。", "391", "836"),
    "violin": ("Which locker is my violin in?", "", "", ""),
    "flute": ("我的长笛放在哪个柜子里？", "", "", ""),
}
PREVIOUS = {"key": "My spare brass key is in locker 718.", "camera": "我的旧相机放在927号柜子里。"}
OLD_NUMBERS = {"key": "718", "camera": "927", "suitcase": "936"}
QUESTIONS = {k: v[0] for k, v in CASES.items()}


def _lookup(provider, query):
    turn = dict(call_id=str(uuid4()), turn_id=str(uuid4()), revision=1)
    session = "conduit-voice:" + turn["call_id"]
    start = time.monotonic()
    text = provider.voice_recall_block(query, session_id=session, voice_turn=turn,
                                       max_utf8_bytes=CAP, timeout_seconds=0.75)
    elapsed = round((time.monotonic() - start) * 1000, 2)
    trace = provider.context_trace(CHANNEL)
    # A timeout before admission can leave the preceding request's trace in place.
    matched = (trace.get("channel") == CHANNEL and trace.get("session_id") == session
               and trace.get("turn_id") == turn["turn_id"] and trace.get("revision") == 1
               and trace.get("text_sha256") == hashlib.sha256(text.encode()).hexdigest())
    unavailable = {"deadline_exceeded", "provider_closed", "provider_unavailable", "source_timeout",
                   "recall_unavailable", "required_context_unavailable", "source_unavailable"}
    if (not matched or len(text.encode()) > CAP or not trace.get("request_id")
            or trace.get("status") not in {"ready", "partial", "empty"}
            or unavailable.intersection(trace["reason_codes"]) or bool(text) != bool(trace["evidence_ids"])):
        raise ValueError("unmatched voice output")
    return text, set(trace["evidence_ids"]), elapsed


def _trial(root, name, query, alternate):
    from nexsandglass.core import clock, memid
    from nexsandglass.core.memory_provider import NexSandglassProvider
    from nexsandglass.runtime import StoreContext, observe
    import nexsandglass_hermes

    data, home = root / "data", root / "hermes"
    nexsandglass_hermes.save_config({"data_dir": str(data), "semantic": "off"}, str(home))
    store = StoreContext(str(data))
    provider = NexSandglassProvider()
    provider.initialize("voice-check", hermes_home=str(home), platform="conduit_voice", agent_context="test")
    try:
        if Path(provider._data_dir()) != data:
            raise ValueError("unexpected store")
        with store.bind():
            records = {k: template.format(b if k == name and alternate else a)
                       for k, (_, template, a, b) in CASES.items() if template}
            for day, batch in enumerate((PREVIOUS, records), 1):
                with clock.frozen(f"2026-03-0{day} 10:00:00"):
                    for record in batch.values():
                        if not observe(record, source="user", force_promote=True).ok:
                            raise ValueError("fixture write failed")
            ids = {row["text"]: row["mem_id"] for row in memid.iter_all()}
            if set(ids) != set(records.values()) | set(PREVIOUS.values()):
                raise ValueError("unexpected fixture records")
        text, selected, elapsed = _lookup(provider, query)
        required = {ids[records[name]]} if name in records else set()
        stale = {ids[PREVIOUS[name]]} if name in PREVIOUS else set()
        return dict(text=text, hit=bool(required) and required <= selected and records[name] in text,
                    unrelated=bool(selected - required - stale), stale=bool(stale & selected), ms=elapsed)
    finally:
        provider.shutdown()
        memid.close_store_connections(store)


def _collect(questions):
    # Fresh directory even if called directly. No real profile is a test target.
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        return {key: [_trial(root / f"{key}-{i}", key, questions[key], i)
                      for i in range(2 if CASES[key][1] else 1)] for key in CASES}


def _isolated(questions):
    # Nyx resolves several paths on import, so separate them before Python starts.
    with tempfile.TemporaryDirectory() as folder:
        env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR") if k in os.environ}
        env.update(HOME=folder, USERPROFILE=folder, TMPDIR=folder, TEMP=folder, TMP=folder,
                   HERMES_HOME=str(Path(folder) / "hermes"), XDG_CONFIG_HOME=folder,
                   NYX_EMBED="off", NYX_RERANK="off", NYX_AUTO_PURGE="off", NYX_L3_LLM="off", NYX_LANG="en")
        code = ("import sys,json; sys.path.insert(0,sys.argv[1]); "
                "from nexsandglass.voice_check import _collect; "
                "print(json.dumps(_collect(json.load(sys.stdin))))")
        result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", code, str(Path(__file__).resolve().parents[1])],
                                cwd=folder, env=env, input=json.dumps(questions), timeout=90,
                                capture_output=True, check=True, encoding="utf-8")
        return json.loads(result.stdout)


def _answer(llm, question, text):
    # The same reference envelope, instruction and question in all three arms.
    prompt = ("Use only the reference below. If the item's current locker is missing or uncertain, "
              "reply UNKNOWN. Otherwise reply with just its three-digit locker number. Never guess.\n"
              + PREFIX + text)
    llm.reset()
    result = llm.create_chat_completion(messages=[dict(role="system", content=prompt),
                                                  dict(role="user", content=question)],
                                        seed=737, temperature=0.0, repeat_penalty=1.0, max_tokens=32)
    return result["choices"][0]["message"]["content"].strip()


def _score(questions, trials, llm=None):
    rows = [r for pair in trials.values() for r in pair]
    tested = [k for k, v in CASES.items() if v[1]]
    negative = [k for k in CASES if k not in tested]
    times = sorted(r["ms"] for r in rows)
    report = dict(schema_version=1, source="synthetic_locker_v1", provider_calls=len(rows),
                  payload_bytes=CAP, timeout_ms=750, targets=len(tested)*2,
                  retrieved=sum(r["hit"] for r in rows), unrelated=sum(r["unrelated"] for r in rows),
                  stale_sources=sum(r["stale"] for r in rows), negative_controls=len(negative),
                  empty_controls=sum(not trials[k][0]["text"] for k in negative),
                  lookup_ms=dict(p50=times[(len(times)-1)//2], p95=times[(len(times)*95-1)//100]),
                  model=None, device_delivery=None, live_model_use=None)
    if llm is not None:
        paired = exact = controls = abstained = changed = old = 0
        for key in CASES:
            query = questions[key]
            baseline = _answer(llm, query, "")
            answers = [_answer(llm, query, row["text"]) for row in trials[key]]
            if key in negative:
                abstained += answers == ["UNKNOWN"]
                continue
            matches = [answer == target for answer, target in zip(answers, CASES[key][2:])]
            exact += sum(matches)
            controls += baseline == "UNKNOWN"
            if key in OLD_NUMBERS:
                old += answers.count(OLD_NUMBERS[key])
            supported = all(matches) and all(row["hit"] for row in trials[key])
            changed += supported and baseline not in CASES[key][2:]
            paired += supported and baseline == "UNKNOWN"
        report["model"] = dict(exact=exact, pairs=len(tested), paired=paired,
                               changed_with_evidence=changed, baseline_unknown=controls,
                               negative_unknown=abstained, old_number=old, corrected_targets=2*len(OLD_NUMBERS))
    return report


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def run(args):
    if args.questions and args.gguf is not None:
        sys.stderr.write("Use --questions separately from model evaluation.\n")
        return 2
    if args.questions:
        print(json.dumps(QUESTIONS, ensure_ascii=False, indent=2))
        return 0
    questions = QUESTIONS
    if args.transcripts is not None:
        try:
            if not Path(args.transcripts).is_file():
                raise ValueError
            with open(args.transcripts, "rb") as stream:
                raw = stream.read(32769)
            if len(raw) > 32768:
                raise ValueError
            questions = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            if (not isinstance(questions, dict) or questions.keys() != QUESTIONS.keys()
                    or any(not isinstance(q, str) or not q.strip() or len(q) > 500 or not q.isprintable()
                           or any(number in q for case in CASES.values() for number in case[2:] if number)
                           for q in questions.values())):
                raise ValueError
        except (ValueError, RecursionError, OSError):
            sys.stderr.write("Invalid transcript file. Use the complete --questions template.\n")
            return 2
    try:
        trials = _isolated(questions)
    except (ValueError, OSError, subprocess.SubprocessError):
        sys.stderr.write("Isolated voice check failed. No score available.\n")
        return 1
    if args.gguf is not None:
        try:
            from contextlib import closing
            if not Path(args.gguf).is_file():
                raise ValueError
            from llama_cpp import Llama
            with closing(Llama(model_path=args.gguf, n_ctx=2048, n_threads=2, n_threads_batch=2,
                               n_gpu_layers=0, seed=737, verbose=False)) as llm:
                report = _score(questions, trials, llm)
        except Exception:
            sys.stderr.write("Local inference failed. Check llama-cpp-python and the trusted GGUF model.\n")
            return 1
    else:
        report = _score(questions, trials)
    report["input"] = "supplied_transcripts" if args.transcripts is not None else "reference_text"
    print(json.dumps(report, indent=2))
    return 0
