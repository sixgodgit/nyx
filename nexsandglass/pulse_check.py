"""Offline checks for Pulse interest evidence and separately supplied outcomes."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


@dataclass(frozen=True)
class Case:
    topic: str
    # In insertion order, including a few intentionally late arrivals.
    history: tuple[tuple[int, str], ...]
    expected_day: int | None = None
    sender: str = "user"


CASES = {
    "zh_interest": Case("具身智能", ((1, "我一直对具身智能感兴趣。"),), 1),
    "en_interest": Case("Robotics", ((2, "I’m interested in ＲＯＢＯＴＩＣＳ!"),), 2),
    "zh_emphasis": Case("陶艺", ((2, "我特别喜欢陶艺。"),), 2),
    "zh_emphasis_about": Case("天文", ((3, "我对天文特别感兴趣。"),), 3),
    "zh_follow": Case("工业设计", ((3, "我最近在关注工业设计。"),), 3),
    "en_follow": Case("pottery", ((4, "I've been following pottery."),), 4),
    "mixed": Case("robotics", ((4, "我正在研究 robotics。"),), 4),
    "unrelated_negation": Case("art", ((1, "I love art."), (6, "I don't like startups.")), 1),
    "reaffirmed": Case("astronomy", ((1, "I like astronomy."), (2, "I stopped following astronomy."),
                                     (7, "I love astronomy.")), 7),
    "later_news": Case("机器人", ((2, "我喜欢机器人。"), (10, "机器人展览明天开幕。")), 2),
    "quote": Case("robotics", ((2, "She said: I love robotics."),)),
    "conditional": Case("天文", ((2, "如果我喜欢天文呢？"),)),
    "question": Case("robotics", ((2, "Do I like robotics?"),)),
    "historical": Case("陶艺", ((2, "我以前喜欢陶艺。"),)),
    "other_speaker": Case("pottery", ((2, "I like pottery."),), sender="participant"),
    "assistant": Case("机器人", ((2, "我喜欢机器人。"),), sender="agent"),
    "same_day": Case("pottery", ((10, "I like pottery."),)),
    "zh_withdrawn": Case("陶艺", ((1, "我喜欢陶艺。"), (10, "我对陶艺已经失去了兴趣。"))),
    "en_withdrawn": Case("robotics", ((1, "I like robotics."), (9, "I'm tired of robotics."))),
    "late_import": Case("pottery", ((9, "I no longer enjoy pottery."), (2, "I like pottery."))),
    "same_second": Case("陶艺", ((2, "我喜欢陶艺。"), (2, "别再提陶艺了。"))),
    "adjacent_word": Case("AI", ((2, "I like email."),)),
}


def _collect():
    from nexsandglass.core import clock, memid
    from nexsandglass.core.memory_provider import NexSandglassProvider
    from nexsandglass.runtime import StoreContext
    import nexsandglass_hermes as hermes

    hits = quiet = positives = 0
    failed = []
    with tempfile.TemporaryDirectory() as folder, clock.frozen("2026-03-10 12:00:00"):
        root = Path(folder).resolve()
        home = root / "hermes"
        os.environ["HERMES_HOME"] = str(home)
        for key, case in CASES.items():
            context = StoreContext(str(root / key))
            hermes.save_config({"data_dir": context.data_dir}, str(home))
            with context.bind():
                try:
                    # An unavailable provider must not get credit for silence.
                    memid.allocate("I love origami.", sender="user", ts="2026-02-26 10:00:00")
                    for day, text in case.history:
                        memid.allocate(text, sender=case.sender, ts=f"2026-03-{day:02d} 10:00:00")
                    found = NexSandglassProvider().pulse_interests(hermes_home=str(home), topics=(case.topic, "origami"))
                    if not found or found[-1] != {"topic": "origami", "date": "2026-02-26"}:
                        raise ValueError("Missing control evidence")
                    found = found[:-1]
                finally:
                    memid.close_store_connections(context)
            if case.expected_day is None:
                ok = found == ()
                quiet += ok
            else:
                positives += 1
                ok = found == ({"topic": case.topic, "date": f"2026-03-{case.expected_day:02d}"},)
                hits += ok
            if not ok:
                failed.append(key)
    return dict(input="synthetic", cases=len(CASES), expected_hints=positives, exact_hints=hits,
                expected_silence=len(CASES) - positives, silent=quiet, failed_cases=failed,
                candidate=None, shown=None, helpful=None, disruptive=None)


def _isolated():
    # Set paths and disable external services before any Nyx module is imported.
    with tempfile.TemporaryDirectory() as folder:
        env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR") if k in os.environ}
        env.update(HOME=folder, USERPROFILE=folder, TMPDIR=folder, TEMP=folder, TMP=folder,
                   HERMES_HOME=folder, XDG_CONFIG_HOME=folder, NYX_EMBED="off", NYX_RERANK="off",
                   NYX_AUTO_PURGE="off", NYX_L3_LLM="off", NYX_VAULT="off")
        code = ("import sys,json; sys.path.insert(0,sys.argv[1]); "
                "from nexsandglass.pulse_check import _collect; print(json.dumps(_collect()))")
        result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", code,
                                 str(Path(__file__).resolve().parents[1])],
                                cwd=folder, env=env, capture_output=True, check=True,
                                encoding="utf-8", timeout=30)
        return json.loads(result.stdout)


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def run(args):
    if args.outcomes is None:
        try:
            result = _isolated()
        except (ValueError, OSError, subprocess.SubprocessError):
            sys.stderr.write("Isolated Pulse check failed. No score available.\n")
            return 1
        print(json.dumps(result, indent=2))
        return int(bool(result["failed_cases"]))

    from .pulse_outcomes import score
    try:
        path = Path(args.outcomes)
        if not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            raw = stream.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError
        rows = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        report = score(rows)
    except (ValueError, OSError, RecursionError):
        sys.stderr.write("Invalid Pulse outcomes. Use a UTF-8 JSON array of unique reports up to 1 MiB.\n")
        return 2
    print(json.dumps(dict(input="supplied_outcomes", **report), indent=2))
    return 0
