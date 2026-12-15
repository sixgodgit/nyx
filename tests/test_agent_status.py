"""Deployment reports carry fixed codes, never raw profile data or runtime errors."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from nexsandglass import status
from nexsandglass.__main__ import main
from nexsandglass.core import secret_vault, vault_client, vault_model
from nexsandglass.core.store_context import current
from nexsandglass_hermes import cli


@pytest.fixture
def profile(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith("NYX_VAULT") or name in ("NEXSANDBASE_HOME", "NYX_OWNER_IDS"):
            monkeypatch.delenv(name)
    home = tmp_path / "private-profile"
    home.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (home / "nyx.json").write_text(json.dumps({"data_dir": str(tmp_path / "memory"),
                                               "owner_ids": ["private-owner"], "vault": "on"}))
    return home


def invoke(capsys, *args, expected=0, hermes=False):
    if hermes:
        parser = argparse.ArgumentParser()
        cli.register_cli(parser)
        parsed = parser.parse_args(["status", "--json", *args])
        code = parsed.func(parsed)
    else:
        code = main(["status", "--json", *args])
    captured = capsys.readouterr()
    assert code == expected, captured
    out = json.loads(captured.out)
    assert out["schema"] == "nyx.status.v1" and out["ok"] == (code == 0)
    for private in ("private-owner", "private-profile", "secret-example", "approved.example"):
        assert private not in captured.out + captured.err
    return out


def test_new_store_no_mutation(profile, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(status.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(secret_vault, "_open", lambda: pytest.fail("opened database"))
    monkeypatch.setattr(secret_vault, "_master_key", lambda **k: pytest.fail("read key"))
    monkeypatch.setattr(vault_client, "request", lambda *a: pytest.fail("sent request"))
    env = dict(os.environ)
    report = invoke(capsys)
    assert report["storage"] == {"source": "profile", "directory": "new"}
    assert report["next_action"] == "prepare_store"
    assert report["vault"]["enabled"]
    assert report["hermes"]["owners_configured"]
    assert not (tmp_path / "memory").exists()
    assert env == dict(os.environ) and current() is None


def test_cli_standalone_and_hermes_same_schema(profile, tmp_path, monkeypatch, capsys):
    import nexsandglass_hermes as nh
    monkeypatch.setattr(nh, "hermes_home", lambda: str(profile))
    monkeypatch.setenv("NYX_VAULT", "off")
    monkeypatch.setenv("NEXSANDBASE_HOME", str(tmp_path))
    assert invoke(capsys) == invoke(capsys, hermes=True)
    state = invoke(capsys)
    assert not state["vault"]["enabled"]
    assert state["warnings"] == ["environment_overrides_profile"]
    assert state["next_action"] == "review_warnings"
    monkeypatch.delenv("HERMES_HOME")
    assert invoke(capsys)["hermes"]["config"] == "standalone"


@pytest.mark.parametrize("data", [b'[1]', b'{"data_dir": [1]}', b'{"owner_ids":true}', b'\xff',
                                  b'{"secret-example":oops}', b'x' * (2**20 + 1)])
def test_bad_input_no_default_fallback(profile, data, capsys):
    (profile / "nyx.json").write_bytes(data)
    report = invoke(capsys, expected=1)
    assert report["hermes"]["config"] == "invalid"
    assert report["storage"]["directory"] == "unchecked"
    assert report["next_action"] == "review_profile"


def test_invalid_profile_and_blocked_store(profile, tmp_path, capsys):
    assert invoke(capsys, "--hermes-home", "relative", expected=1)["next_action"] == "review_profile"
    assert invoke(capsys, "--hermes-home", "", expected=1)["next_action"] == "review_profile"
    (tmp_path / "memory").touch()
    assert invoke(capsys, expected=1)["next_action"] == "review_permissions"


def test_no_isolation_by_default(profile, monkeypatch, capsys):
    monkeypatch.setenv("NYX_VAULT", "off")
    report = invoke(capsys, "--require-isolated", expected=1)
    assert report["issues"] == ["isolation_not_verified"]
    assert report["review_by"] == ("administrator" if sys.platform == "linux" else "operator")
    assert invoke(capsys, "--probe-service", expected=1)["issues"] == ["service_not_configured"]


def test_environment_evidence_does_not_authorize(monkeypatch, profile, capsys):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("NYX_VAULT_SERVICE", "1007:example")
    report = invoke(capsys, "--require-isolated", expected=1)
    assert report["environment"]["os"] == "macos"
    assert "unsupported_service_host" in report["issues"]
    assert report["vault"]["service"] == "blocked"


def test_check_local_material_without_opening(profile, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("NYX_VAULT_BACKEND", "file")
    root = tmp_path / "memory"
    root.mkdir()
    db = root / secret_vault.DB_NAME
    db.write_bytes(b"secret-example")
    result = invoke(capsys, expected=1)
    assert "check_existing_key" in result["issues"]
    assert result["next_action"] == "preserve_vault_and_review"
    assert list(root.iterdir()) == [db]
    assert db.read_bytes() == b"secret-example"


@pytest.fixture
def service(profile, monkeypatch):
    if sys.platform != "linux":
        pytest.skip("Linux service only")
    monkeypatch.setenv("NYX_VAULT_SERVICE", "3001:personal")
    monkeypatch.setattr(os, "geteuid", lambda: 3002)
    return {"backend": "service", "client_uid": 3002, "admin_uid": 3003, "hold_seconds": 604800,
            "policy": vault_model.ModelRoute("https://approved.example/v1/chat/completions",
                                             "secret-example", str(profile)).serialize()}


def test_service_passive_then_authenticated_probe(profile, service, capsys, monkeypatch):
    calls = []
    def rpc(target, op, **fields):
        calls.append((target, op, fields))
        return service
    monkeypatch.setattr(vault_client, "rpc", rpc)
    initial = invoke(capsys)
    assert initial["next_action"] == "probe_service" and not calls
    assert invoke(capsys, "--require-isolated")["vault"]["service"] == "verified"
    assert calls == [("3001:personal", "doctor", {"profile": str(profile), "store": str(profile.parent / "memory")})]
    assert current() is None


@pytest.mark.parametrize("change", [{"client_uid": 3003}, {"admin_uid": 0}, {"admin_uid": 3001},
                                    {"hold_seconds": 10}, {"policy": "secret-example"}, {"backend": "file"}])
def test_reject_incomplete_or_wrong_reply(service, change, capsys, monkeypatch):
    monkeypatch.setattr(vault_client, "request", lambda op: dict(service, **change))
    report = invoke(capsys, "--require-isolated", expected=1)
    assert report["vault"]["service"] == "rejected"
    assert report["review_by"] == "administrator"


@pytest.mark.parametrize("env,value", [("NYX_VAULT_KEY", "secret-example"), ("NYX_VAULT_MODEL_API_KEY", "secret-example"),
                                      ("NYX_VAULT_BACKEND", "file"), ("NYX_VAULT_SERVICE", ""),
                                      ("NYX_VAULT_SERVICE", "3002:same"), ("NYX_VAULT", "off")])
def test_conflicts_never_fall_back(service, env, value, capsys, monkeypatch):
    monkeypatch.setenv(env, value)
    monkeypatch.setattr(vault_client, "request", lambda *a: pytest.fail("unsafe probe"))
    assert invoke(capsys, "--require-isolated", expected=1)["vault"]["service"] == "blocked"


def test_service_unavailable_and_missing_owner(service, profile, capsys, monkeypatch):
    def offline(*a):
        raise vault_client.Unavailable("secret-example")
    monkeypatch.setattr(vault_client, "request", offline)
    assert invoke(capsys, "--require-isolated", expected=1)["vault"]["service"] == "unavailable"
    (profile / "nyx.json").write_text('{"vault":"on"}')
    assert "missing_owner_ids" in invoke(capsys, expected=1)["issues"]


def test_module_cli_clean_json(profile, tmp_path, monkeypatch):
    monkeypatch.setenv("NYX_VAULT", "off")
    monkeypatch.setenv("NEXSANDBASE_HOME", str(tmp_path / "memory"))
    p = subprocess.run([sys.executable, "-m", "nexsandglass", "status", "--json"],
                       capture_output=True, text=True, timeout=20)
    assert p.returncode == 0 and json.loads(p.stdout)["next_action"] == "prepare_store"
    assert not (tmp_path / "memory").exists()


def test_key_permissions_and_missing_dependencies(profile, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(status.importlib.util, "find_spec", lambda name: None)
    report = invoke(capsys, expected=1)
    assert report["next_action"] == "review_dependencies"
    key = tmp_path / "config" / "nyx" / "vault.key"
    key.parent.mkdir(parents=True)
    key.mkdir()
    report = invoke(capsys, expected=1)
    assert report["vault"]["key_file"] == "unsafe"
    assert report["next_action"] == "review_permissions"


def test_failed_inspection_does_not_emit_exceptions(profile, capsys, monkeypatch):
    def fail(*args):
        raise RuntimeError("secret-example")
    monkeypatch.setattr(status, "_directory", fail)
    result = invoke(capsys, expected=1)
    assert result["issues"] == ["inspection_failed"]


def test_local_wal_prevents_service_probe(service, tmp_path, monkeypatch, capsys):
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / (secret_vault.DB_NAME + "-wal")).touch()
    monkeypatch.setattr(vault_client, "request", lambda *a: pytest.fail("unsafe probe"))
    result = invoke(capsys, "--require-isolated", expected=1)
    assert result["next_action"] == "preserve_vault_and_review"


def test_systemctl_alone_is_not_systemd(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(status.shutil, "which", lambda name: "/example/" + name)
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: "other")
    monkeypatch.setenv("container", "secret-example")
    facts = status._environment()
    assert facts["container_hint"] and facts["systemctl_on_path"]
    assert facts["init"] == "unconfirmed"
