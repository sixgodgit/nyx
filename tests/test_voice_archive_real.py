"""Optional archive replay through actual Hermes discovery and Conduit saves."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(not (os.environ.get("HERMES_AGENT_SRC") and os.environ.get("CONDUIT_NOTIFIER_SRC")),
                    reason="Requires real Hermes and compatible Conduit source checkouts")
def test_real_voice_archive_replay(tmp_path):
    source = Path(os.environ["CONDUIT_NOTIFIER_SRC"])/"dashboard/api/voice_calls.py"
    if not source.exists() or "conduit.voice-archive.v1" not in source.read_text(encoding="utf-8"):
        pytest.skip("This Conduit source predates the optional voice archive protocol")
    script = Path(__file__).parent/"integration/voice_archive_check.py"
    result = subprocess.run([sys.executable, str(script), "--json", str(tmp_path/"voice-archive.json")],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, (result.stdout+result.stderr)[-5000:]
