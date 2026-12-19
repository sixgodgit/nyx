"""Provision one systemd vault from a trusted administrator installation.

The root process never imports user plugins, opens the client's database or
follows paths supplied by the Hermes profile. Run profile checks as the client
and initialize the dedicated database as the service account.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time

from .core import secret_vault as vault, vault_client
from .core.vault_model import ModelRoute

ETC = Path("/etc/nyx-vault")
STATE = Path("/var/lib/nyx-vault")
UNITS = Path("/etc/systemd/system")
PYTHON = Path("/opt/nyx-vault/bin/python")
SYSTEMCTL = "/usr/bin/systemctl"
SYSUSERS = "/usr/bin/systemd-sysusers"
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "HOME": "/"}


class Refused(Exception):
    """Fixed codes only. No raw child output reaches the operator or agent."""


def check(ok, code):
    if not ok:
        raise Refused(code)


def _path(value):
    # Unit arguments never contain quoting, substitutions or specifiers.
    return (re.fullmatch(r"/[A-Za-z0-9._/-]{1,512}", value)
            and not value.startswith("//") and os.path.normpath(value) == value)


def _validate(a):
    check(a.name != "inputs" and re.fullmatch(r"[a-z][a-z0-9-]{0,19}", a.name), "invalid_name")
    check(0 < a.client_uid < 4294967295 and a.client_uid != 65534, "invalid_client")
    check(_path(a.hermes_home) and _path(a.client_store), "invalid_path")
    try:
        route = ModelRoute(a.endpoint, a.model, a.hermes_home)
    except ValueError:
        raise Refused("invalid_route") from None
    check(re.fullmatch(r"https://[A-Za-z0-9._:/-]{1,512}", a.endpoint)
          and not a.model.startswith("-"), "invalid_route")
    return route


def _unit(a):
    _validate(a)
    return f"""[Unit]
Description=Nyx isolated vault {a.name}
After=network.target

[Service]
Type=simple
User=nyxsvc-{a.name}
Group=nyxsvc-{a.name}
UMask=0077
Environment=NYX_VAULT_BACKEND=file
ExecStart={PYTHON} -I -m nexsandglass.vault_service serve --name {a.name} --client-uid {a.client_uid} --admin-uid {a.admin_uid} --root {STATE}/{a.name} --key {ETC}/{a.name}/vault.key --api-key {ETC}/{a.name}/provider.key --profile {a.hermes_home} --client-store {a.client_store} --endpoint {a.endpoint} --model {a.model}
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths={STATE}/{a.name}
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
RestrictSUIDSGID=yes
LockPersonality=yes
LimitCORE=0
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
"""


def _trusted(path, *, private=False, directory=False):
    for parent in path.parents:
        info = parent.lstat()
        check(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
              "untrusted_directory")
    info = path.lstat()
    check(info.st_uid == 0 and not info.st_mode & (0o077 if private else 0o022), "unsafe_permissions")
    check(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
          "unsafe_file")


def _runtime():
    check(sys.platform == "linux" and hasattr(os, "geteuid"), "linux_required")
    check(Path("/run/systemd/system").is_dir() and Path("/proc/1/comm").read_text().strip() == "systemd"
          and all(os.access(path, os.X_OK) for path in (SYSTEMCTL, SYSUSERS)), "systemd_required")
    check(os.geteuid() == 0, "administrator_required")
    check(sys.flags.isolated and Path(sys.executable) == PYTHON and
          Path(__file__).resolve().is_relative_to(PYTHON.parent.parent), "trusted_runtime_required")
    _trusted(PYTHON.parent, directory=True)
    _trusted(PYTHON.resolve(strict=True))
    _trusted(Path(__file__))
    _trusted(UNITS, directory=True)
    check(vault._have_crypto(), "vault_dependency_required")
    check(Path("/usr/sbin/nologin").is_file(), "nologin_required")
    check(not any(k.startswith("NYX_VAULT") for k in os.environ), "use_clean_environment")


def _run(cmd, *, account=None, data=None, timeout=30):
    kwargs = {}
    env = dict(ENV)
    if account is not None:
        kwargs.update(user=account.pw_uid, group=account.pw_gid, extra_groups=[])
        env["HOME"] = account.pw_dir
    return subprocess.run(cmd, env=env, cwd="/", input=data or "", text=True, capture_output=True,
                          timeout=timeout, **kwargs)


def _system(*args):
    result = _run([SYSTEMCTL, *args])
    check(result.returncode == 0, "systemd_command_failed")
    return result.stdout.strip()


def _write(path, content, user=None, mode=0o600):
    # Private staging under an administrator-owned parent. Never replace
    # a previous installation, key or unfinished file.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
    with os.fdopen(fd, "wb") as stream:
        if isinstance(content, Path):
            with content.open("rb") as source:
                shutil.copyfileobj(source, stream)
        else:
            stream.write(content.encode())
        stream.flush()
        os.fchmod(fd, mode)
        if user:
            os.fchown(fd, user.pw_uid, user.pw_gid)
        os.fsync(fd)


@contextmanager
def _lock():
    import fcntl
    _trusted(ETC, directory=True)
    check(ETC.stat().st_mode & 0o001, "service_directory_not_traversable")
    fd = os.open(ETC, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _inputs(a):
    source = ETC / "inputs" / a.name
    _trusted(source, private=True, directory=True)
    provider = source / "provider.key"
    _trusted(provider, private=True)
    check(0 < provider.stat().st_size <= 16384, "invalid_provider_key")
    api = provider.read_bytes().strip()
    check(api and all(33 <= b <= 126 for b in api), "invalid_provider_key")
    key, db = source / "vault.key", source / vault.DB_NAME
    check(not any(os.path.lexists(str(db) + ext) for ext in ("-wal", "-shm", "-journal")),
          "snapshot_not_offline")
    if a.from_snapshot:
        for path in (key, db):
            _trusted(path, private=True)
        check(0 < key.stat().st_size <= 256 and db.stat().st_size > 0, "invalid_snapshot")
    else:
        check(not any(os.path.lexists(path) for path in (key, db)), "snapshot_present")
    return source


def _accounts(a, create):
    import grp
    import pwd
    names = ("nyxsvc-" + a.name, "nyxop-" + a.name)
    if create:
        for name in names:
            for lookup in (pwd.getpwnam, grp.getgrnam):
                try:
                    lookup(name)
                except KeyError:
                    continue
                raise Refused("account_conflict")
        if not a.apply:
            return None
        spec = "".join(f'u {n} - "Nyx isolated vault" / /usr/sbin/nologin\n' for n in names)
        check(_run([SYSUSERS, "-"], data=spec).returncode == 0, "account_creation_failed")
    service, admin = (pwd.getpwnam(n) for n in names)
    for account in (service, admin):
        group = grp.getgrgid(account.pw_gid)
        check(account.pw_uid not in (0, 65534, a.client_uid) and account.pw_shell == "/usr/sbin/nologin"
              and group.gr_name == account.pw_name and not group.gr_mem
              and set(os.getgrouplist(account.pw_name, account.pw_gid)) == {account.pw_gid}, "unsafe_account")
    check(service.pw_uid != admin.pw_uid, "unsafe_account")
    a.admin_uid = admin.pw_uid
    return service


def _child(account, method, a, *args):
    # Pass only canonical paths, policy and numeric IDs, never credential bytes.
    code = ("import sys,json,argparse; from nexsandglass import vault_setup as v; "
            f"v.{method}(argparse.Namespace(**json.loads(sys.argv[1])), *sys.argv[2:])")
    return _run([str(PYTHON), "-I", "-c", code, json.dumps(vars(a)), *args], account=account)


def _client_check(a, target="", bound=""):
    from . import status
    from .core.vault_custody import HOLD_SECONDS
    cfg, state = status._config(a.hermes_home)
    data = os.path.expanduser(cfg.get("data_dir") or "~/.neurobase")
    check(state == "loaded" and os.path.isabs(data) and os.geteuid() == a.client_uid
          and os.path.realpath(a.hermes_home) == a.hermes_home
          and os.path.realpath(data) == a.client_store, "profile_mismatch")
    if target and not bound:
        os.environ["NYX_VAULT_SERVICE"] = target
    report = status.inspect(home=a.hermes_home, require_isolated=bool(target))
    details = report["vault"]
    check(report["ok"] and report["hermes"]["owners_configured"] and details["enabled"]
          and not details["local_database"] and details["key_file"] == "absent", "client_not_ready")
    if target:
        check(vault_client.target() == target, "target_mismatch")
        reply = vault_client.rpc(target, "doctor", profile=a.hermes_home, store=a.client_store)
        check(reply["admin_uid"] == a.admin_uid and reply["hold_seconds"] >= HOLD_SECONDS
              and reply["policy"] == _validate(a).serialize(), "policy_mismatch")


def _initialize(a):
    """Run only once, without root rights. No rekey or policy change on imports."""
    from .core.vault_custody import Custody, service_store
    from .core.store_context import StoreContext
    root, keys = STATE / a.name, ETC / a.name
    route = _validate(a)
    os.umask(0o077)
    os.environ["NYX_VAULT_BACKEND"] = "file"
    key = keys / "vault.key"
    if not a.from_snapshot:
        check(not os.path.lexists(root / vault.DB_NAME), "database_present")
        store = StoreContext(str(root), settings={"NYX_VAULT": "on"},
                             credential_getter={"NYX_VAULT_KEY": key.read_text("ascii").strip()}.get)
        with store.bind(), closing(vault._open()) as c, c:
            vault._check_key(c, vault._subkeys(vault._master_key(False))[1], write=True)
            c.execute("INSERT INTO meta(k,v) VALUES('private_model', ?)", (route.serialize(),))
    with service_store(root, key).bind():
        Custody(a.client_uid, a.admin_uid, a.client_store, route, (keys / "provider.key").read_text("ascii").strip())


def _check_material(a):
    """As the service UID, check existing private files without opening SQLite."""
    from .core.vault_custody import private, service_store
    root, keys = STATE / a.name, ETC / a.name
    service_store(root, keys / "vault.key")
    api = keys / "provider.key"
    private(api)
    check(0 < api.stat().st_size <= 16384 and (root / vault.DB_NAME).stat().st_size > 0,
          "invalid_material")


def _stage(a, source, service):
    root, keys = STATE / a.name, ETC / a.name
    root.mkdir(mode=0o700)
    keys.mkdir(mode=0o700)
    _write(keys / "provider.key", source / "provider.key", service)
    if a.from_snapshot:
        _write(root / vault.DB_NAME, source / vault.DB_NAME, service)
        _write(keys / "vault.key", source / "vault.key", service)
    else:
        _write(keys / "vault.key", base64.b64encode(secrets.token_bytes(32)).decode() + "\n", service)
    for directory in (root, keys):
        os.chown(directory, service.pw_uid, service.pw_gid)
    check(_child(service, "_initialize", a).returncode == 0, "vault_initialization_failed")


def _activate(a, unit, client, target, binding, report):
    name = unit.name
    if a.apply and ("install_unit" in report["actions"] or
                    _system("show", "-p", "NeedDaemonReload", "--value", name) == "yes"):
        _system("daemon-reload")
    check(_system("show", "-p", "FragmentPath", "--value", name) == str(unit)
          and not _system("show", "-p", "DropInPaths", "--value", name), "unexpected_unit")
    for action, state in (("enable", "is-enabled"), ("start", "is-active")):
        if _run([SYSTEMCTL, state, "--quiet", name]).returncode != 0:
            report["actions"].append(action)
            if a.apply:
                _system(action, name)
    if not binding.exists():
        report["actions"].append("bind_client")
    if not a.apply:
        return
    for _ in range(10):
        if not _child(client, "_client_check", a, target).returncode:
            break
        time.sleep(0.3)
    else:
        raise Refused("service_not_verified")
    if not binding.exists():
        _write(binding, target + "\n", mode=0o644)
    check(_child(client, "_client_check", a, target, "bound").returncode == 0, "client_not_verified")
    report.update(verified=True, next_action="verify_hermes")


def _deploy(a, report):
    import pwd
    client = pwd.getpwuid(a.client_uid)
    check(os.path.isabs(client.pw_dir) and not client.pw_name.startswith(("nyxop-", "nyxsvc-")),
          "invalid_client")
    unit = UNITS / f"nyx-vault-{a.name}.service"
    registry = Path(vault_client.BINDINGS)
    binding = registry / str(a.client_uid)
    receipt = ETC / (a.name + ".json")
    new = not os.path.lexists(receipt)
    repair = getattr(a, "repair", False)
    check(not repair or not new, "missing_receipt")
    missing_unit = not os.path.lexists(unit)
    for path in (registry, STATE):
        if os.path.lexists(path):
            _trusted(path, directory=True)
            check(path.stat().st_mode & 0o001, "service_directory_not_traversable")
    if new:
        check(not any(os.path.lexists(p) for p in (binding, unit, STATE / a.name, ETC / a.name)),
              "existing_deployment")
        check(_system("show", "-p", "LoadState", "--value", unit.name) == "not-found", "unit_conflict")
        source = _inputs(a)
        report["actions"].extend(["create_accounts", "import_snapshot" if a.from_snapshot else "create_vault",
                                  "install_unit"])
    else:
        _trusted(receipt, private=True)
        if missing_unit:
            check(repair, "unit_repair_required")
        else:
            _trusted(unit)
    check(_child(client, "_client_check", a).returncode == 0, "client_not_ready")
    service = _accounts(a, new)
    if not service:
        report["actions"].extend(["enable", "start", "bind_client"])
        return
    target = f"{service.pw_uid}:{a.name}"
    spec = json.dumps(dict(target=target, unit=_unit(a), snapshot=a.from_snapshot), sort_keys=True)
    if new:
        for path in (STATE, registry):
            if not path.exists():
                path.mkdir(mode=0o755)
                path.chmod(0o755)
        _stage(a, source, service)
        _write(unit, _unit(a), mode=0o644)
        _write(receipt, spec)
    else:
        check(receipt.read_text() == spec and (missing_unit or unit.read_text() == _unit(a)),
              "deployment_changed")
        if os.path.lexists(binding):
            _trusted(binding)
            check(binding.read_text() == target + "\n", "binding_changed")
        if repair:
            check(_child(service, "_check_material", a).returncode == 0, "review_service_material")
        if missing_unit:
            check(_system("show", "-p", "LoadState", "--value", unit.name) == "not-found"
                  and not _system("show", "-p", "DropInPaths", "--value", unit.name), "unit_conflict")
            report["actions"].append("install_unit")
            if not a.apply:
                return
            _write(unit, _unit(a), mode=0o644)
    _activate(a, unit, client, target, binding, report)


def deploy(a):
    report = dict(schema="nyx.vault-setup.v1", ok=False, verified=False, apply=a.apply, actions=[],
                  issues=[], next_action="review")
    try:
        _validate(a)
        _runtime()
        with _lock():
            _deploy(a, report)
        report["ok"] = True
        if not a.apply:
            report["next_action"] = "apply" if report["actions"] else "verify"
    except Refused as exc:
        report["issues"].append(str(exc))
        if str(exc) in ("administrator_required", "trusted_runtime_required"):
            report["next_action"] = "administrator_setup"
    except BlockingIOError:
        report["issues"].append("deployment_busy")
    except (OSError, ValueError, KeyError, OverflowError, subprocess.SubprocessError):
        report["issues"].append("deployment_unavailable")
    return report


def main(argv=None):
    cli = argparse.ArgumentParser(prog="nyx vault-setup", allow_abbrev=False)
    cli.add_argument("--name", default="personal")
    cli.add_argument("--client-uid", type=int, required=True)
    for arg in ("hermes-home", "client-store", "endpoint", "model"):
        cli.add_argument("--" + arg, required=True)
    cli.add_argument("--from-snapshot", action="store_true", help="use prepared offline vault.db and vault.key")
    cli.add_argument("--repair", action="store_true", help="repair a recorded deployment without provisioning")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="provision and verify the service")
    mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args(argv)
    report = deploy(args)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print("Nyx vault", report["next_action"])
        for code in report["actions"] + report["issues"]:
            print("  -", code)
    return 0 if report["ok"] else 1
