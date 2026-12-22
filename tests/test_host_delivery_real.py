"""Optional request-level integration with an actual Hermes checkout."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(not os.environ.get("HERMES_AGENT_SRC"), reason="Requires real Hermes source checkout")
def test_real_hermes_delivery(tmp_path):
    hermes = Path(os.environ["HERMES_AGENT_SRC"])
    loader = hermes / "plugins/memory/__init__.py"
    if (not (hermes / "agent/turn_api_request.py").is_file() or not loader.is_file()
            or "def register_hook(" not in loader.read_text(encoding="utf-8")):
        pytest.skip("This Hermes version predates request hooks for memory providers")
    script = Path(__file__).parent / "integration/host_delivery_check.py"
    result = subprocess.run([sys.executable, str(script), "--json", str(tmp_path / "host-delivery.json")],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, (result.stdout + result.stderr)[-5000:]
