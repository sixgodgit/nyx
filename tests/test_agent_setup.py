"""One-profile release transactions. All package and network calls are simulated."""
import json
import os
from pathlib import Path
import shutil
import stat
from subprocess import CompletedProcess

import pytest

from nexsandglass.__main__ import main
from nexsandglass_hermes import deploy as d

ROOT = Path(__file__).resolve().parents[1]
SHA = "1" * 40
TARGET = d.install._version()


def result(data="", code=0):
    return CompletedProcess([], code, data, "sensitive-host-output")


@pytest.fixture
def host(tmp_path, monkeypatch):
    home = tmp_path / "profile"
    home.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (data / "vault.db").write_bytes(b"synthetic ciphertext")
    (home / "nyx.json").write_text(json.dumps(dict(owner_ids=["private-owner"], data_dir=str(data), vault="off")))
    (home / "config.yaml").write_text('{"memory": {"provider": ""}, "secret": "private-config"}')
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("NEXSANDBASE_HOME", str(data))
    monkeypatch.delenv("NYX_VAULT_SERVICE", raising=False)
    state = dict(version=None, disabled=False, calls=[], editable=False, fail=None, modern=True)
    monkeypatch.setattr(d.install, "find_hermes", lambda: ("hermes", "host-python"))

    def run(cmd, env=None, **kwargs):
        state["calls"].append(cmd)
        if cmd[0] == "git":
            return result(f"{'2'*40}\trefs/tags/v{TARGET}\n{SHA}\trefs/tags/v{TARGET}^{{}}\n")
        if cmd[0] == "host-python":
            assert env["HERMES_HOME"] == str(home)
            provider = json.loads((home / "config.yaml").read_text())["memory"]["provider"]
            return result(json.dumps([provider, state["disabled"], state["version"], state["editable"]]))
        if "--print-runtime-command" in cmd:
            return result(code=2)
        if "--help" in cmd:
            assert env["HERMES_HOME"] != str(home)
            return result("install --ref --no-deps --yes-deps" if state["modern"] else "install --force")
        assert env["HERMES_HOME"] == str(home)
        if cmd[1:3] == ["plugins", "install"]:
            assert cmd[4:] == ["--enable", "--yes-deps", "--ref", SHA]
            plugins = home / "plugins"
            shutil.copytree(ROOT / cmd[3].split("/")[-1], plugins / "nyx", ignore=shutil.ignore_patterns("__pycache__"))
            (plugins / ".install-metadata.json").write_text(json.dumps({
                "nyx": dict(pinned=True, revision=SHA, source=d._REPO + "#" + cmd[3].split("/")[-1])}))
            state["version"] = TARGET
            if state["fail"] == "install":
                return result(code=1)
        elif cmd[1:3] == ["nyx", "status"]:
            return result(json.dumps(dict(schema="nyx.status.v1", ok=True, version=TARGET,
                                          hermes=dict(config="loaded"), vault=dict(service="not_configured"))))
        elif cmd[1:3] == ["memory", "status"]:
            return result("Provider: nyx\nStatus: " + ("not available" if state["fail"] else "available"))
        else:
            assert cmd[1:] == ["config", "set", "memory.provider", "nyx"]
        cfg = json.loads((home / "config.yaml").read_text())
        cfg["memory"]["provider"] = "nyx"
        (home / "config.yaml").write_text(json.dumps(cfg))
        return result()

    monkeypatch.setattr(d.install, "_run", run)
    return home, state


def contents(path):
    return {f.relative_to(path): f.read_bytes() for f in path.rglob("*") if f.is_file()}


def test_cli_plan_apply_and_repeat(host, capsys):
    home, state = host
    before = contents(home.parent)
    for args, changes in [([], True), (["--dry-run"], True), (["--auto"], True), (["--apply"], False)]:
        assert main(["setup", "--json", *args]) == 0
        output = capsys.readouterr()
        assert not output.err
        assert all(value not in output.out for value in (str(home), "private-", "sensitive-", SHA))
        report = json.loads(output.out)
        assert report["schema"] == "nyx.setup.v1" and bool(report["actions"]) == changes
        if not report["apply"]:
            assert not report["verified"] and contents(home.parent) == before
            assert not any(cmd[0] == "git" for cmd in state["calls"])
        elif changes:
            assert report["verified"] and report["next_action"] == "restart_hermes"
            backup = home / report["backup"]
            assert stat.S_IMODE(backup.stat().st_mode) == 0o700
            assert (backup / "snapshot/config.yaml").read_bytes() == before[Path("profile/config.yaml")]
            installed = contents(home.parent)
        else:
            assert report["verified"] and contents(home.parent) == installed
    assert (home / "nyx.json").read_bytes() == before[Path("profile/nyx.json")]
    assert (home.parent / "data/vault.db").read_bytes() == b"synthetic ciphertext"
    assert sum(cmd[0] == "git" for cmd in state["calls"]) == 1


@pytest.mark.parametrize("fail", [None, "install", "verify"])
def test_migration_and_recovery(host, fail):
    home, state = host
    state.update(version="7.30.1", fail=fail)
    d.install.write_shim(str(home))
    (home / "config.yaml").write_text('{"memory":{"provider":"nexsandglass"}}')
    before = contents(home.parent)
    report = d.deploy(apply=True)
    assert report["actions"] == ["upgrade_package", "migrate_shim", "migrate_provider", "install_pinned_release"]
    assert report["ok"] == (fail is None)
    if fail:
        assert report["recovery"] == "profile_restored" and report["dependencies_may_have_changed"]
        assert all((home.parent / name).read_bytes() == data for name, data in before.items())
        assert not (home / ".nyx-release").exists() and not (home / "plugins/.install-metadata.json").exists()
        assert not (home / ".nyx-installing").exists()
        state["fail"] = None
        assert d.deploy(apply=True)["ok"]
    assert (home / ".nyx-release").read_text() == SHA
    assert d.deploy()["actions"] == []


@pytest.mark.parametrize("variant", ["hermes-plugin", "hermes-plugin-vector"])
def test_official_entry_upgrade_and_pin(host, variant):
    home, state = host
    state["version"] = "7.30.1"
    plugin = home / "plugins/nyx"
    shutil.copytree(ROOT / variant, plugin, ignore=shutil.ignore_patterns("__pycache__"))
    manifest = plugin / "plugin.yaml"
    manifest.write_text(manifest.read_text().replace(TARGET, "7.30.1"))
    meta = home / "plugins/.install-metadata.json"
    meta.write_text(json.dumps({"nyx": dict(pinned=True, revision="a"*40, source=d._REPO+"#"+variant)}))
    assert "user_pinned_plugin" in d.deploy(apply=True)["issues"]
    (home / ".nyx-release").write_text("a"*40)
    report = d.deploy(apply=True)
    assert report["ok"] and "upgrade_plugin" in report["actions"]
    assert any(cmd[1:4] == ["plugins", "install", "sixgodgit/nyx/" + variant] for cmd in state["calls"])


@pytest.mark.parametrize("problem", [
    "provider_conflict", "provider_disabled", "custom_plugin", "downgrade_refused", "editable_install",
    "unsafe_profile_file", "unsafe_directory", "duplicate_plugins", "unfinished_setup", "check_profile_config",
    "storage_conflict", "isolation_not_verified", "specify_active_profile", "unknown_version",
])
def test_refuse_before_changes(host, problem, monkeypatch):
    home, state = host
    if problem == "provider_conflict":
        (home / "config.yaml").write_text('{"memory":{"provider":"some-other-private-provider"}}')
    elif problem == "provider_disabled":
        state["disabled"] = True
    elif problem == "downgrade_refused":
        state["version"] = "10.0.0"
    elif problem == "editable_install":
        state.update(editable=True, version="7.30.1")
    elif problem == "unknown_version":
        state["version"] = "private-development-build"
    elif problem == "custom_plugin":
        d.install.write_shim(str(home))
        with (home / "plugins/nyx/__init__.py").open("a") as source:
            source.write("# local edits")
    elif problem == "unsafe_profile_file":
        (home / "config.yaml").unlink()
        (home / "config.yaml").symlink_to(home / "nyx.json")
    elif problem == "unsafe_directory":
        (home / "plugins").symlink_to(home.parent / "data")
    elif problem == "duplicate_plugins":
        (home / "plugins/sandglass").mkdir(parents=True)
    elif problem == "unfinished_setup":
        (home / ".nyx-installing").mkdir()
    elif problem == "check_profile_config":
        (home / "nyx.json").write_text("{")
    elif problem == "storage_conflict":
        monkeypatch.setenv("NEXSANDBASE_HOME", str(home / "other"))
    elif problem == "specify_active_profile":
        monkeypatch.delenv("HERMES_HOME")
        monkeypatch.setattr(d.install, "default_hermes_home", lambda: str(home))
        (home / "active_profile").write_text("private-profile")
    before = contents(home.parent)
    report = d.deploy(apply=True, require_isolated=problem == "isolation_not_verified")
    assert not report["ok"] and problem in report["issues"]
    assert not any(cmd[0] == "git" for cmd in state["calls"])
    assert "private" not in json.dumps(report)
    assert before == contents(home.parent)


def test_late_config_change_preserved(host, monkeypatch):
    home, state = host
    def changed(version):
        (home / "config.yaml").write_text("concurrent edit")
        return SHA
    monkeypatch.setattr(d, "_revision", changed)
    report = d.deploy(apply=True)
    assert "profile_changed" in report["issues"]
    assert (home / "config.yaml").read_text() == "concurrent edit"
    assert not (home / "plugins").exists()


def test_legacy_reuses_installer_with_staging(host, monkeypatch, capsys):
    home, state = host
    state["modern"] = False
    def pip(py, extras):
        assert py == "host-python" and extras == []
        print("private-pip-log")
        state["version"] = TARGET
        return True, ""
    monkeypatch.setattr(d.install, "pip_install", pip)
    monkeypatch.setattr(d.install, "verify", lambda *a: dict(provider="NexSandglassProvider", available=True))
    assert main(["setup", "--apply", "--json"]) == 0
    out = capsys.readouterr().out
    assert "private" not in out
    assert json.loads(out)["plugin"] == "shim"
    assert d.deploy(apply=True)["next_action"] == "none"


def test_multiline_official_launcher(tmp_path, monkeypatch):
    (tmp_path / "hermes_cli").mkdir()
    launch = ["/opt/python", "-I", "-c", f"sys.path.insert(0, {str(tmp_path)!r}); import hermes_bootstrap"]
    monkeypatch.setattr(d.install, "_hermes", lambda *a: result(json.dumps(launch)))
    assert d._runtime("hermes", None, str(tmp_path)) == ("/opt/python", str(tmp_path))


def test_changed_release_provenance_rolls_back(host, monkeypatch):
    home, state = host
    run = d.install._run
    original = (home / "config.yaml").read_bytes()
    def wrong_commit(cmd, **kwargs):
        response = run(cmd, **kwargs)
        if cmd[1:3] == ["plugins", "install"] and "--ref" in cmd:
            meta = home / "plugins/.install-metadata.json"
            meta.write_text(meta.read_text().replace(SHA, "f"*40))
        return response
    monkeypatch.setattr(d.install, "_run", wrong_commit)
    report = d.deploy(apply=True)
    assert report["recovery"] == "profile_restored" and "release_mismatch" in report["issues"]
    assert original == (home / "config.yaml").read_bytes()
    assert not (home / "plugins/nyx").exists()


def test_status_is_not_a_substring(host, monkeypatch):
    home, state = host
    run = d.install._run
    def unavailable(cmd, **kwargs):
        if cmd[1:3] == ["memory", "status"]:
            return result("Provider: nyx\nStatus: unavailable\nOther features available")
        return run(cmd, **kwargs)
    monkeypatch.setattr(d.install, "_run", unavailable)
    report = d.deploy(apply=True)
    assert not report["ok"] and "provider_unavailable" in report["issues"]


def test_modified_manifest_refused(host):
    home, state = host
    dest = home / "plugins/nyx"
    shutil.copytree(ROOT / "hermes-plugin", dest, ignore=shutil.ignore_patterns("__pycache__"))
    manifest = dest / "plugin.yaml"
    manifest.write_text(manifest.read_text().replace("kind: exclusive", "kind: custom"))
    assert "custom_plugin" in d.deploy(apply=True)["issues"]
    assert "kind: custom" in manifest.read_text()


def test_no_host_or_failed_lookup_reports_fixed_codes(host, monkeypatch):
    home, state = host
    monkeypatch.setattr(d.install, "find_hermes", lambda: (None, None))
    assert d.deploy(apply=True)["issues"] == ["hermes_not_found"]
    monkeypatch.setattr(d.install, "find_hermes", lambda: ("hermes", "host-python"))
    def failure(*args, **kwargs):
        raise RuntimeError("private subcommand output")
    monkeypatch.setattr(d.install, "_run", failure)
    report = d.deploy(apply=True)
    assert report["issues"] == ["setup_failed"] and "private" not in json.dumps(report)
