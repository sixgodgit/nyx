"""Actual Git snapshot validation, including upstream checkout EOL rules."""
import subprocess

from tests.integration.language_host_check import source_matches_head


def test_snapshot_checks_content_and_untracked_sources_with_declared_checkout_eol(tmp_path):
    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    git("init")
    (tmp_path/".gitattributes").write_text("*.ps1 text eol=crlf\n")
    (tmp_path/"host.py").write_text("VALUE = 1\n")
    powershell = tmp_path/"host.ps1"
    powershell.write_bytes(b"Write-Output 1\n")
    git("add", ".")
    git("-c", "user.name=LANG06", "-c", "user.email=lang06@example.invalid", "commit", "-m", "freeze")
    powershell.write_bytes(b"Write-Output 1\r\n")
    assert source_matches_head(tmp_path)
    (tmp_path/"host.py").write_text("VALUE = 2\n")
    assert not source_matches_head(tmp_path)
    git("checkout", "--", "host.py")
    (tmp_path/"extra.py").write_text("UNTRACKED = True\n")
    assert not source_matches_head(tmp_path)
