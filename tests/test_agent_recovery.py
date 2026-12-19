"""Simulate SIGKILL boundaries and explicit, reversible profile rollback."""
import json
import os
import shutil

import pytest

from tests.test_agent_setup import host, contents, ROOT, TARGET
from nexsandglass.__main__ import main
from nexsandglass_hermes import deploy as d, recovery as r

pytestmark = pytest.mark.skipif(os.name != "posix", reason="profile locking requires POSIX")


def previous(host, kind="hermes-plugin", version="7.32.1"):
    home, state = host
    state["version"] = version
    plugin = home / "plugins/nyx"
    shutil.copytree(ROOT / kind, plugin, ignore=shutil.ignore_patterns("__pycache__"))
    manifest = plugin / "plugin.yaml"
    manifest.write_text(manifest.read_text().replace(TARGET, version))
    (home / "config.yaml").write_text('{"memory":{"provider":"nyx"},"secret":"private-config"}')
    return plugin


def interrupt(home, moved):
    plan = d.deploy()
    work = home / ".nyx-installing"
    work.mkdir(mode=0o700)
    for path in r.files(home):
        if path.exists():
            shutil.copy2(path, work / path.name)
    r.prepare(home, work, plan)
    if moved:
        (home / "plugins/nyx").rename(work / "nyx")
    return work


@pytest.mark.parametrize("moved", [True, False])
def test_preparation_interrupted(host, moved, capsys):
    home, _ = host
    previous(host)
    original = r.fingerprint(home)
    work = interrupt(home, moved)
    before = contents(home.parent)
    assert main(["recover", "--json"]) == 0
    output = capsys.readouterr().out
    assert "private" not in output and str(home) not in output
    assert json.loads(output)["risk"] == "safe" and before == contents(home.parent)
    assert main(["recover", "--apply", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["next_action"] == "rerun_setup"
    assert not work.exists() and r.fingerprint(home) == original
    assert r.recover(apply=True)["actions"] == []


@pytest.mark.parametrize("upgrade", [True, False])
@pytest.mark.parametrize("phase", ["installed", "verified"])
def test_finish_verification(host, phase, upgrade):
    home, _ = host
    if upgrade:
        previous(host)
    res = d.deploy(apply=True)
    work = home / ".nyx-installing"
    (home / res["backup"] / "snapshot").rename(work)
    r.write(work, r._load(work), phase)
    res = r.recover(apply=True)
    assert res["ok"] and res["verified"] and res["recovery"] == "setup_completed"
    assert not work.exists() and r._load(home / res["backup"] / "snapshot")["phase"] == "verified"


@pytest.mark.parametrize("case", ["legacy", "running", "drift", "tampered", "insecure", "busy", "isolation"])
def test_stop_without_mutating(host, case):
    home, _ = host
    previous(host)
    work = interrupt(home, True)
    if case == "legacy":
        (work / "transaction.json").unlink()
    if case == "running":
        r.write(work, r._load(work), "running")
    if case == "drift":
        (home / "config.yaml").write_text("private-change")
    if case == "tampered":
        (work / "nyx/README.md").write_text("modified")
    if case == "insecure":
        work.chmod(0o755)
    before = contents(home.parent)
    if case == "busy":
        with r.lock(home):
            assert d.deploy(apply=True)["issues"] == ["setup_busy"]
            result = r.recover(apply=True)
    else:
        result = r.recover(apply=True, require_isolated=case == "isolation")
    assert result["risk"] == "blocked" and not result["ok"]
    assert before == contents(home.parent) and "private" not in json.dumps(result)


@pytest.mark.parametrize("kind", ["hermes-plugin", "hermes-plugin-vector"])
def test_rollback_and_redo_preserve_new_data(host, kind):
    home, state = host
    previous(host, kind)
    old = r.fingerprint(home)
    result = d.deploy(apply=True)
    current = r.fingerprint(home)
    db = home.parent / "data/vault.db"
    db.write_bytes(b"new encrypted record")
    memory = home.parent / "data/nyx.db"
    memory.write_bytes(b"new memories")
    state["calls"].clear()
    for target in [old, current]:
        backup = result["backup"]
        before = contents(home.parent)
        preview = r.recover(rollback=backup)
        assert preview["risk"] == "confirmation_required" and preview["ok"]
        assert before == contents(home.parent)
        result = r.recover(rollback=backup, apply=True)
        assert result["verified"] and result["installed"] == TARGET
        assert not result["dependencies_may_have_changed"]
        assert r.fingerprint(home) == target and result["backup"] != backup
        assert db.read_bytes() == b"new encrypted record" and memory.read_bytes() == b"new memories"
        assert not any(cmd[0] == "git" or ("install" in cmd and "--help" not in cmd) for cmd in state["calls"])


@pytest.mark.parametrize("case", ["config", "plugin", "receipt", "symlink", "settings", "version", "name",
                                   "missing", "isolation", "old", "new", "different_profile"])
def test_rollback_fails_closed(host, case):
    home, state = host
    if case != "new":
        previous(host, version="7.30.1" if case == "old" else "7.32.1")
    backup = d.deploy(apply=True)["backup"]
    source = home / backup / "snapshot"
    if case == "config":
        (home / "config.yaml").write_text("private-edits")
    if case == "plugin":
        (home / "plugins/nyx/README.md").write_text("local edits")
    if case == "receipt":
        (home / ".nyx-release").write_text("other")
    if case == "symlink":
        (source / "config.yaml").unlink()
        (source / "config.yaml").symlink_to(home / "config.yaml")
    if case == "settings":
        (home / "nyx.json").write_bytes((home / "nyx.json").read_bytes() + b" ")
    if case == "version":
        state["version"] = "7.32.1"
    if case == "name":
        backup = "../" + backup
    if case == "missing":
        (source / "transaction.json").unlink()
    if case == "different_profile":
        copy = home.parent / "other"
        shutil.copytree(home, copy)
        home = copy
    before = contents(home.parent)
    res = r.recover(str(home), rollback=backup, apply=True, require_isolated=case == "isolation")
    assert not res["ok"] and res["risk"] == "blocked" and "private" not in json.dumps(res)
    assert contents(home.parent) == before


def test_rejected_rollback_restores_current_plugin(host):
    home, state = host
    previous(host)
    backup = d.deploy(apply=True)["backup"]
    before = r.fingerprint(home)
    state["fail"] = "verify"
    res = r.recover(rollback=backup, apply=True)
    assert not res["ok"] and res["recovery"] == "profile_restored"
    assert r.fingerprint(home) == before


def test_concurrent_edits_during_verification_are_never_rewound(host, monkeypatch):
    home, _ = host
    previous(host)
    def change(*args):
        (home / "config.yaml").write_text("private-edit")
    monkeypatch.setattr(d, "_verify", change)
    res = d.deploy(apply=True)
    assert not res["ok"] and res["recovery"] == "review_backup"
    assert (home / ".nyx-installing/nyx").is_dir()
    assert not r.recover(apply=True)["ok"]
    assert (home / "config.yaml").read_text() == "private-edit"


def test_change_during_copy_preserved(host, monkeypatch):
    home, _ = host
    previous(host)
    backup = d.deploy(apply=True)["backup"]
    stage = r._stage
    def changed(*args):
        stage(*args)
        (home / "config.yaml").write_text("private-change")
    monkeypatch.setattr(r, "_stage", changed)
    report = r.recover(rollback=backup, apply=True)
    assert not report["ok"] and "profile_changed" in report["issues"]
    assert (home / "config.yaml").read_text() == "private-change"
    assert d._plugin(home / "plugins/nyx") == ("standard", TARGET)
