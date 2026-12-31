"""Probe the Hermes pre-agent cron gate in a synthetic profile, without scheduling.

Set HERMES_AGENT_SRC to a trusted checkout exposing cron.scheduler_pregate.
The only host entry point invoked is run_pre_agent_gates. No model or delivery.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]


def run(root, source):
    home = root / "profile"
    scripts = home / "scripts"
    scripts.mkdir(parents=True)
    data = root / "synthetic"
    for key in list(os.environ):
        if key not in {"PATH", "SystemRoot", "WINDIR", "LANG"}:
            del os.environ[key]
    os.environ.update(HOME=str(root), USERPROFILE=str(root), HERMES_HOME=str(home),
                      NEXSANDBASE_HOME=str(data), XDG_CONFIG_HOME=str(root / "config"),
                      NYX_EMBED="off", NYX_RERANK="off", NYX_L3_LLM="off", NYX_AUTO_PURGE="off")
    sys.path[:0] = [str(REPO), str(source)]
    from cron import scheduler_pregate
    from cron.scheduler import SILENT_MARKER
    from nexsandglass.core import clock, followups, memid
    from nexsandglass.core.sandglass_paths import _NB
    from nexsandglass.runtime import StoreContext

    if Path(_NB) != data or not Path(scheduler_pregate.__file__).resolve().is_relative_to(source):
        raise RuntimeError("Unexpected test store or Hermes module")

    # The script emits a boolean only. It never writes the event into a cron log.
    script = scripts / "check.py"
    script.write_text(f"""import json, os, sys
sys.path.insert(0, {str(REPO)!r})
os.environ.update(NEXSANDBASE_HOME={str(data)!r}, NYX_EMBED="off", NYX_AUTO_PURGE="off")
from nexsandglass.runtime import StoreContext
from nexsandglass.core import clock, followups
with StoreContext({str(data)!r}).bind(), clock.frozen("2026-03-03 10:00:00"):
    wake = any(item["state"] == "awaiting" for item in followups.due(proactive=True))
print(json.dumps({{"wakeAgent": wake}}))
""", encoding="utf-8")
    checks = {}

    def check(label, expected):
        job = dict(id="synthetic", name="check", prompt="Dry run only", script=script.name, deliver="local")
        early, _, output = scheduler_pregate.run_pre_agent_gates(job, job["id"], job["name"], None, None)
        if expected:
            assert early is None and output == (True, '{"wakeAgent": true}'), label
        else:
            assert early and early[0] and early[2] == SILENT_MARKER and "wakeAgent=false" in early[1], label
        checks[label] = True

    try:
        with StoreContext(str(data)).bind(), clock.frozen("2026-03-03 10:00:00"):
            check("empty", False)
            with clock.frozen("2026-03-01 10:00:00"):
                memid.allocate("我明天有腾讯的面试。", sender="user")
                followups.refresh()
            check("awaiting", True)
            followups.switch(False)
            check("disabled", False)
            followups.switch(True)
            item, = followups.due(proactive=True)
            count = followups.record_applied(((item["mem_id"], item["event_key"]),))
            assert count == 1
            check("cooled", False)
            with clock.frozen("2026-03-01 12:00:00"):
                memid.allocate("我明天有一场考试。", sender="user")
                followups.refresh()
            check("another_event", True)
            memid.allocate("我的考试取消了。", sender="user")
            followups.refresh()
            check("cancelled", False)
    finally:
        memid.close_store_connections()
    return checks


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable verification")
    checkout = Path(os.environ["HERMES_AGENT_SRC"]).resolve(strict=True)
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(run(Path(folder).resolve(), checkout)))
