"""Plan, role separation, activation gates and failure containment. Never run systemctl."""
from argparse import Namespace
import json
import os
from pathlib import Path
import stat
import sys
from types import SimpleNamespace

import pytest

from nexsandglass import vault_setup as setup
from nexsandglass.__main__ import main
from nexsandglass.core import secret_vault as vault, vault_client as client

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux service install")


@pytest.fixture
def args():
    return Namespace(name="personal", client_uid=13001, hermes_home="/srv/hermes", client_store="/srv/store",
                     endpoint="https://models.example/v1/chat/completions", model="private-model",
                     apply=False, from_snapshot=False, json=True)


@pytest.mark.parametrize("key,value", [
    ("name", "a.service"), ("name", "../other"), ("name", "inputs"), ("client_uid", 0), ("client_uid", 65534),
    ("hermes_home", "/dev/../etc"), ("hermes_home", "/tmp/%i"), ("client_store", "/tmp/$USER"),
    ("client_store", "/path\nExecStart=/bin/sh"), ("client_store", "relative"), ("model", "--option"),
    ("endpoint", "http://host/chat/completions"), ("endpoint", "https://api/chat/completions?token=example"),
    ("endpoint", "https://x/%i/chat/completions"), ("endpoint", "https://username@host/chat/completions")
])
def test_untrusted_arguments_cannot_reach_privileged_steps(args, key, value, monkeypatch):
    setattr(args, key, value)
    args.apply = True
    monkeypatch.setattr(setup, "_runtime", lambda: pytest.fail("unexpected provisioning"))
    report = setup.deploy(args)
    assert not report["ok"] and not report["actions"] and report["issues"][0].startswith("invalid_")
    assert "private-model" not in json.dumps(report)


def test_unit_sandbox_and_secret_paths(args):
    args.admin_uid = 13002
    unit = setup._unit(args)
    assert "User=nyxsvc-personal" in unit and "Group=nyxsvc-personal" in unit
    assert "--client-uid 13001 --admin-uid 13002" in unit and " -I -m nexsandglass.vault_service serve " in unit
    for directive in ("UMask=0077", "ProtectSystem=strict", "NoNewPrivileges=yes", "CapabilityBoundingSet=\n",
                      "ProtectHome=yes", "LimitCORE=0", "ReadWritePaths=/var/lib/nyx-vault/personal"):
        assert directive in unit
    assert "NYX_VAULT_KEY" not in unit and "NYX_VAULT_MODEL_API_KEY" not in unit


def test_cli_permission_failure_no_output_leaks(monkeypatch, capsys):
    def denied():
        raise setup.Refused("administrator_required")
    monkeypatch.setattr(setup, "_runtime", denied)
    monkeypatch.setattr(setup, "_run", lambda *a, **k: pytest.fail("must not attempt sudo"))
    assert main(["vault-setup", "--hermes-home", "/srv/private", "--client-store", "/srv/secret",
                 "--endpoint", "https://example/v1/chat/completions", "--client-uid", "13001",
                 "--model", "private-model", "--json", "--apply"]) == 1
    output = capsys.readouterr()
    assert not output.err and "private" not in output.out and "example" not in output.out
    report = json.loads(output.out)
    assert report["schema"] == "nyx.vault-setup.v1" and report["next_action"] == "administrator_setup"
    assert not report["verified"] and report["issues"] == ["administrator_required"]


@pytest.fixture
def registry(tmp_path, monkeypatch):
    for k in tuple(os.environ):
        if k.startswith("NYX_VAULT"):
            monkeypatch.delenv(k)
    registry = tmp_path / "clients"
    registry.mkdir()
    monkeypatch.setattr(client, "BINDINGS", str(registry))
    monkeypatch.setattr(os, "geteuid", lambda: 13001)
    path = registry / "13001"
    real = os.lstat
    def owned(name, *args, **kwargs):
        info = real(name, *args, **kwargs)
        if name in (str(tmp_path), str(registry), str(path)):
            return SimpleNamespace(st_mode=info.st_mode, st_nlink=info.st_nlink, st_size=info.st_size, st_uid=0)
        return info
    monkeypatch.setattr(os, "lstat", owned)
    return path


def test_registry_and_explicit_target_compatibility(registry, monkeypatch):
    assert not client.configured()
    monkeypatch.setenv("NYX_VAULT_SERVICE", "1007:legacy")
    assert client.target() == "1007:legacy"
    registry.write_text("1008:personal\n")
    assert client.configured() and not client.target()
    monkeypatch.delenv("NYX_VAULT_SERVICE")
    assert client.target() == "1008:personal"
    monkeypatch.setenv("NYX_VAULT_BACKEND", "file")
    assert not client.target() and vault.backend() == "service"
    with pytest.raises(vault.VaultError):
        vault._open()


@pytest.mark.parametrize("defect", ["empty", "wrong", "writable", "hardlink", "symlink", "unreadable"])
def test_corrupt_binding_cannot_fall_back(registry, monkeypatch, defect):
    registry.write_text("1008:personal")
    if defect == "empty":
        registry.write_text("")
    if defect == "wrong":
        registry.write_text("1008:personal\nother")
    if defect == "writable":
        registry.chmod(0o666)
    if defect == "hardlink":
        os.link(registry, registry.with_suffix(".other"))
    if defect == "symlink":
        registry.unlink()
        registry.symlink_to("missing")
    if defect == "unreadable":
        real = os.lstat
        def inaccessible(path, *args, **kwargs):
            if path == str(registry):
                raise PermissionError
            return real(path, *args, **kwargs)
        monkeypatch.setattr(os, "lstat", inaccessible)
    assert client.configured() and not client.target() and vault.backend() == "service"
    with pytest.raises(vault.VaultError):
        vault._open()


@pytest.fixture
def layout(tmp_path, monkeypatch):
    import pwd
    for module, name, path in [(setup, "ETC", "config"), (setup, "STATE", "state"),
                               (setup, "UNITS", "units"), (client, "BINDINGS", "clients")]:
        directory = tmp_path / path
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
        monkeypatch.setattr(module, name, str(directory) if name == "BINDINGS" else directory)
    source = setup.ETC / "inputs/personal"
    source.mkdir(mode=0o700, parents=True)
    (source / "provider.key").write_text("synthetic-key")
    monkeypatch.setattr(setup, "_runtime", lambda: None)
    monkeypatch.setattr(setup, "_trusted", lambda *args, **kw: None)
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir="/home/client", pw_name="client"))
    monkeypatch.setattr(setup, "_run", lambda *a, **k: SimpleNamespace(returncode=1))
    state = dict(calls=[], verification=0, client=0)
    def system(*args):
        state["calls"].append(args[0])
        if "LoadState" in args:
            return "not-found"
        if "FragmentPath" in args:
            return str(setup.UNITS / "nyx-vault-personal.service")
        return ""
    def child(account, method, args, *params):
        return SimpleNamespace(returncode=state["verification" if params else "client"])
    def accounts(a, new):
        if new and not a.apply:
            return None
        a.admin_uid = 13002
        return SimpleNamespace(pw_uid=13003)
    monkeypatch.setattr(setup, "_system", system)
    monkeypatch.setattr(setup, "_accounts", accounts)
    monkeypatch.setattr(setup, "_stage", lambda *a: state["calls"].append("stage"))
    monkeypatch.setattr(setup, "_child", child)
    monkeypatch.setattr(setup.time, "sleep", lambda t: None)
    return state


def test_dry_run_and_recovery_before_client_switch(layout, args, monkeypatch):
    binding = Path(client.BINDINGS) / "13001"
    plan = setup.deploy(args)
    assert plan["ok"] and not plan["verified"] and "create_vault" in plan["actions"]
    assert layout["calls"] == ["show"] and not binding.exists()
    layout["verification"] = 1
    args.apply = True
    failed = setup.deploy(args)
    assert failed["issues"] == ["service_not_verified"] and not binding.exists()
    layout["verification"] = 0
    applied = setup.deploy(args)
    assert applied["ok"] and applied["verified"]
    assert binding.read_text() == "13003:personal\n"
    assert stat.S_IMODE(binding.stat().st_mode) == 0o644
    monkeypatch.setattr(setup, "_run", lambda *a, **k: SimpleNamespace(returncode=0))
    assert setup.deploy(args)["actions"] == []
    assert layout["calls"].count("stage") == 1
    assert layout["calls"].count("daemon-reload") == 1
    args.model = "other"
    assert setup.deploy(args)["issues"] == ["deployment_changed"]


def test_no_cleartext_or_source_mutations_on_conflict(layout, args):
    source = setup.ETC / "inputs/personal"
    db = source / "vault.db"
    db.write_bytes(b"synthetic-database")
    args.apply = True
    assert setup.deploy(args)["issues"] == ["snapshot_present"]
    args.from_snapshot = True
    (source / "vault.db-wal").touch()
    assert setup.deploy(args)["issues"] == ["snapshot_not_offline"]
    assert db.read_bytes() == b"synthetic-database" and "stage" not in layout["calls"]


def test_conflicting_client_stops_before_accounts(layout, args, monkeypatch):
    layout["client"] = 1
    args.apply = True
    monkeypatch.setattr(setup, "_accounts", lambda *a: pytest.fail("must not create accounts"))
    assert setup.deploy(args)["issues"] == ["client_not_ready"]
    assert not (Path(client.BINDINGS) / "13001").exists()


def test_write_preserves_existing_files(tmp_path):
    p = tmp_path / "vault.key"
    setup._write(p, "original")
    with pytest.raises(FileExistsError):
        setup._write(p, "new")
    assert p.read_text() == "original" and stat.S_IMODE(p.stat().st_mode) == 0o600


def test_repair_only_recreates_recorded_missing_unit(layout, args):
    args.repair = args.apply = True
    assert setup.deploy(args)["issues"] == ["missing_receipt"]
    args.repair = False
    assert setup.deploy(args)["verified"]
    unit = setup.UNITS / "nyx-vault-personal.service"
    original = unit.read_bytes()
    unit.unlink()
    assert setup.deploy(args)["issues"] == ["unit_repair_required"]
    args.repair = True
    args.apply = False
    assert setup.deploy(args)["actions"] == ["install_unit"] and not unit.exists()
    args.apply = True
    args.model = "other"
    assert setup.deploy(args)["issues"] == ["deployment_changed"] and not unit.exists()
    args.model = "private-model"
    assert setup.deploy(args)["verified"] and original == unit.read_bytes()
    assert layout["calls"].count("stage") == 1
    unit.write_text("custom")
    assert setup.deploy(args)["issues"] == ["deployment_changed"] and unit.read_text() == "custom"


def test_repair_stops_on_missing_material(layout, args, monkeypatch):
    args.apply = True
    assert setup.deploy(args)["verified"]
    unit = setup.UNITS / "nyx-vault-personal.service"
    unit.unlink()
    args.repair = True
    monkeypatch.setattr(setup, "_child", lambda account, method, *rest:
                        SimpleNamespace(returncode=int(method == "_check_material")))
    assert setup.deploy(args)["issues"] == ["review_service_material"] and not unit.exists()
