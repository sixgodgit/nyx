"""Optional bounded reads through actual Hermes discovery and Conduit HTTP."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(not (os.environ.get("HERMES_AGENT_SRC") and os.environ.get("CONDUIT_NOTIFIER_SRC")),
                    reason="Requires real Hermes and compatible Conduit source checkouts")
def test_real_bounded_voice_recall(tmp_path):
    source = Path(os.environ["CONDUIT_NOTIFIER_SRC"])/"dashboard/api/memory.py"
    if "MEMORY_VOICE_RECALL_MAX_UTF8_BYTES" not in source.read_text(encoding="utf-8"):
        pytest.skip("This Conduit source predates the optional bounded voice route")
    script = Path(__file__).parent/"integration/voice_budget_check.py"
    result = subprocess.run([sys.executable, str(script), "--json", str(tmp_path/"bounded-voice.json")],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, (result.stdout+result.stderr)[-5000:]
