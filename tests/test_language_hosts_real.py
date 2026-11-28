"""Optional real-host language matrix; no live service or speech required."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(not (os.environ.get("HERMES_AGENT_SRC") and os.environ.get("CONDUIT_NOTIFIER_SRC")),
                    reason="Requires real Hermes and Conduit notifier source checkouts")
def test_real_host_language_matrix(tmp_path):
    script = Path(__file__).parent/"integration/language_host_check.py"
    result = subprocess.run([sys.executable, str(script), "--json", str(tmp_path/"hosts.json")],
                            capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, (result.stdout+result.stderr)[-5000:]
