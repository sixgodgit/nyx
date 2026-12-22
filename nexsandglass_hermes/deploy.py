"""Plan and apply one Nyx release to one existing Hermes profile."""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from . import install

_REPO = "https://github.com/sixgodgit/nyx.git"
# Shipped entry points (standard and vector) since v7.16. Never identify
# ownership by looking for the string "nyx" inside arbitrary Python.
_ENTRIES = {
    "313b1ca2d34fb89b37eb4b409a29999c7f58c13104cee8f617894a4b0afd94a7": "standard",
    "fa6150c86befde8950ecb6a5ed5057cefa2aa0a8a1c4fd3bdc8acc757246ae27": "vector",
    # Entries with optional Hermes delivery hooks.
    "40569a940e3f2884b0fbd562d5ae52e4619ddf69ff5f237ad65bb8ce859efe9c": "standard",
    "4803eccf84be45bd8481e91945013c7507fdd810ab1fd9f4a056bb407f346568": "vector",
}
_MANIFESTS = {
    "standard": "3d8a10a913e4863601cbc690b8b51199f621b3178999991e0d180d986f5d3b04",
    "vector": "7c2541783585f6aae8d150faa1742edf105de2fac7217ce71ca2b819f1f04b51",
}
_VERSION = re.compile(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}")


class Blocked(Exception):
    """Only fixed reason codes cross the CLI boundary."""


def _check(condition, reason):
    if not condition:
        raise Blocked(reason)


def _read(path):
    if not os.path.lexists(path):
        return None
    info = path.lstat()
    _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 2 ** 20,
           "unsafe_profile_file")
    return path.read_bytes()


def _directory(path):
    if os.path.lexists(path):
        _check(not path.is_symlink() and path.is_dir() and
               not getattr(path, "is_junction", lambda: False)(), "unsafe_directory")


def _plugin(path):
    _directory(path)
    if not path.exists():
        return "absent", None
    allowed = {"__init__.py", "cli.py", "plugin.yaml", "README.md", "after-install.md"}
    for child in path.iterdir():
        if child.name == "__pycache__":
            _directory(child)
            continue
        _check(child.name in allowed, "custom_plugin")
        _read(child)
    _check(all((path / name).is_file() for name in ("plugin.yaml", "__init__.py", "cli.py")), "custom_plugin")
    manifest = (path / "plugin.yaml").read_text(encoding="utf-8")
    match = re.search(r"^version: (\S+)$", manifest, re.M)
    _check(match and _VERSION.fullmatch(match[1]) and manifest.startswith("name: nyx\n"), "custom_plugin")
    version = match[1]
    entry = (path / "__init__.py").read_text(encoding="utf-8")
    cli = (path / "cli.py").read_text(encoding="utf-8")
    _check(cli == install.CLI_SHIM, "custom_plugin")
    if any(entry == template.format(mark=install._SHIM_MARK, version=version)
           for template in (install.SHIM, install._LEGACY_SHIM)):
        _check(manifest == install.PLUGIN_YAML.format(name="nyx", version=version), "custom_plugin")
        return "shim", version
    kind = _ENTRIES.get(hashlib.sha256(entry.encode()).hexdigest())
    _check(kind, "custom_plugin")
    normalized = manifest.replace(version, "{version}")
    _check(hashlib.sha256(normalized.encode()).hexdigest() == _MANIFESTS[kind], "custom_plugin")
    return kind, version


# Query the host interpreter, never the temporary uvx environment. Load YAML
# with Hermes's own dependency. Do not initialize a provider during planning.
_HOST = """
import importlib.metadata as md, importlib.util, json, os, sys
from pathlib import Path
home = Path(os.environ["HERMES_HOME"])
if len(sys.argv) > 1:
    sys.path.insert(0, sys.argv[1])
if importlib.util.find_spec("pm") and importlib.util.find_spec("pm.environments"):
    from pm.environments import committed_venv, site_packages
    from pm.paths import repo_root
    selected = committed_venv(repo_root())
    if selected:
        sys.path.insert(0, str(site_packages(selected)))
import yaml
path = home / "config.yaml"
cfg = yaml.safe_load(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
if cfg is None:
    cfg = {}
provider = cfg.get("memory", {}).get("provider")
disabled = cfg.get("plugins", {}).get("disabled", [])
try:
    dist = md.distribution("nyx-memory")
    version = dist.version
    editable = json.loads(dist.read_text("direct_url.json") or "{}").get("dir_info", {}).get("editable", False)
except md.PackageNotFoundError:
    version, editable = None, False
print(json.dumps([provider, "nyx" in disabled, version, editable]))
"""


def _runtime(exe, py, scratch):
    # The official multi-line launcher is not a Python shebang. Ask for the
    # installation-bound interpreter and extract only the checkout literal.
    # Never eval the launcher's bootstrap or run a command from its output.
    result = install._hermes(exe, scratch, "--print-runtime-command")
    if result.returncode == 0 and result.stdout.lstrip().startswith("["):
        command = json.loads(result.stdout)
        _check(command[1:3] == ["-I", "-c"] and os.path.isabs(command[0]), "unknown_launcher")
        for node in ast.walk(ast.parse(command[3])):
            if (isinstance(node, ast.Call) and ast.unparse(node.func) == "sys.path.insert"
                    and len(node.args) == 2 and isinstance(node.args[1], ast.Constant)):
                root = node.args[1].value
                _check(os.path.isabs(root) and (Path(root) / "hermes_cli").is_dir(), "unknown_launcher")
                return command[0], root
        raise Blocked("unknown_launcher")
    _check(py, "hermes_python_not_found")
    return py, None


def _host(runtime, home):
    py, root = runtime
    cmd = [py, "-B", "-I", "-c", _HOST, root] if root else [py, "-B", "-c", _HOST]
    r = install._run(cmd, env={**os.environ, "HERMES_HOME": str(home)}, timeout=45)
    _check(not r.returncode, "host_inspection_failed")
    provider, disabled, version, editable = json.loads(r.stdout)
    _check(not disabled, "provider_disabled")
    _check(provider in (None, "", "builtin", "nyx", "nexsandglass"), "provider_conflict")
    _check(version is None or _VERSION.fullmatch(version), "unknown_version")
    return provider, version, editable


def _revision(version):
    tag = "refs/tags/v" + version
    result = install._run(["git", "ls-remote", "--tags", _REPO, tag, tag + "^{}"], timeout=45)
    refs = {ref: sha for sha, ref in (line.split() for line in result.stdout.splitlines())}
    sha = refs.get(tag + "^{}", refs.get(tag, ""))
    _check(result.returncode == 0 and re.fullmatch("[a-f0-9]{40}", sha), "release_unavailable")
    return sha


def _preflight(home, isolated, report):
    from nexsandglass import status
    from nexsandglass.core import vault_client
    report["require_isolated"] = isolated or vault_client.configured()
    checks = status.inspect(home=str(home), require_isolated=report["require_isolated"])
    report["warnings"] = checks["warnings"]
    report["issues"] = list(checks["issues"])
    _check(checks["ok"], "preflight_failed")
    _check("existing_backend_unknown" not in checks["warnings"], "review_existing_vault")
    _check("environment_overrides_profile" not in checks["warnings"], "storage_conflict")


def _snapshot(home):
    plugins = home / "plugins"
    _directory(plugins)
    target = plugins / "nyx"
    _directory(target)
    return {path: _read(path) for path in (
        home / "nyx.json", home / "config.yaml", home / ".nyx-release", plugins / ".install-metadata.json",
        target / "__init__.py", target / "cli.py", target / "plugin.yaml")}


def _plan(home, report):
    _check(home.is_absolute(), "profile_unavailable")
    _directory(home)
    _check(home.is_dir(), "profile_unavailable")
    plugins = home / "plugins"
    _directory(plugins)
    snapshot = _snapshot(home)
    _check(not install.legacy_dirs(str(home)), "duplicate_plugins")
    _check(not os.path.lexists(home / ".nyx-installing"), "unfinished_setup")
    _preflight(home, report["require_isolated"], report)
    kind, plugin_version = _plugin(plugins / "nyx")
    raw = snapshot[plugins / ".install-metadata.json"]
    metadata = json.loads(raw) if raw is not None else {}
    record = metadata.get("nyx", {})
    receipt = _read(home / ".nyx-release")
    _check(receipt is None or record.get("pinned"), "release_record_conflict")
    if record:
        _check(kind in ("standard", "vector"), "different_plugin_source")
        source = _REPO + "#hermes-plugin" + ("-vector" if kind == "vector" else "")
        _check(not record.get("catalog") and record.get("source") == source, "different_plugin_source")
        if record.get("pinned"):
            _check(receipt and receipt.decode() == record.get("revision"), "user_pinned_plugin")
    exe, py = install.find_hermes()
    _check(exe, "hermes_not_found")
    with tempfile.TemporaryDirectory() as scratch:
        runtime = _runtime(exe, py, scratch)
        help_text = install.plugin_install_help(exe, scratch)
    provider, current, editable = _host(runtime, home)
    target = report["target"]
    for previous in (current, plugin_version):
        if previous:
            _check(tuple(map(int, previous.split("."))) <= tuple(map(int, target.split("."))), "downgrade_refused")
    _check(not editable or current == target, "editable_install")
    _check("install" in help_text, "unknown_hermes_cli")
    modern = "--no-deps" in help_text
    _check(modern or not runtime[1], "unknown_hermes_cli")
    _check(modern or not report["require_isolated"], "host_cannot_verify_isolation")
    report.update(installed=current, provider=provider, plugin=kind, installer="hermes" if modern else "legacy")
    actions = report["actions"]
    if current != target:
        actions.append("upgrade_package" if current else "install_package")
    if kind == "absent":
        actions.append("install_plugin")
    elif modern and kind == "shim":
        actions.append("migrate_shim")
    elif plugin_version != target:
        actions.append("upgrade_plugin")
    if provider != "nyx":
        actions.append("migrate_provider" if provider == "nexsandglass" else "select_provider")
    if actions:
        if modern:
            _check("--yes-deps" in help_text and "--ref" in help_text, "unsupported_plugin_installer")
            actions.append("install_pinned_release")
        else:
            _check(kind in ("absent", "shim") and not record, "legacy_host_conflict")
    return exe, runtime, snapshot


def _verify(exe, runtime, home, report):
    provider, version, _ = _host(runtime, home)
    kind, plugin_version = _plugin(home / "plugins" / "nyx")
    _check(provider == "nyx" and version == report["target"]
           and plugin_version == report.get("plugin_target", version), "version_or_provider_mismatch")
    if report["installer"] == "hermes":
        r = install._hermes(exe, str(home), "nyx", "status", "--json",
                            *(["--require-isolated"] if report["require_isolated"] else []))
        _check(not r.returncode, "host_status_failed")
        status = json.loads(r.stdout)
        _check(status["schema"] == "nyx.status.v1" and status["ok"] and status["version"] == version
               and status["hermes"]["config"] in ("loaded", "defaults")
               and status["vault"]["service"] in ("not_configured", "verified")
               and (not report["require_isolated"] or status["vault"]["service"] == "verified"), "host_status_failed")
        memory = install._hermes(exe, str(home), "memory", "status")
        _check(not memory.returncode and re.search(r"^\s*Provider:\s+nyx\s*$", memory.stdout, re.M)
               and re.search(r"^\s*Status:\s+available\b", memory.stdout, re.M), "provider_unavailable")
    else:
        result = install.verify(runtime[0], str(home))
        _check(result.get("provider") == "NexSandglassProvider" and result.get("available"), "provider_unavailable")
    report.update(verified=True, installed=version, plugin=kind)


def _apply(exe, runtime, home, report, snapshot, *, rollback=None):
    from . import recovery
    import contextlib
    import io
    modern = report["installer"] == "hermes"
    sha = _revision(report["target"]) if modern and not rollback else None
    plugins = home / "plugins"
    plugin = plugins / "nyx"
    work = home / ".nyx-installing"
    try:
        work.mkdir(mode=0o700)
    except FileExistsError:
        raise Blocked("unfinished_setup") from None
    files = recovery.files(home)
    original = {}
    moved = False
    started = False
    journal = None
    try:
        _check(_snapshot(home) == snapshot and _plugin(plugin)[0] == report["plugin"], "profile_changed")
        _check(_host(runtime, home)[1] == report["installed"], "runtime_changed")
        for path in files:
            original[path] = _read(path)
            if original[path] is not None:
                shutil.copy2(path, work / path.name)
        _check(_snapshot(home) == snapshot, "profile_changed")
        journal = recovery.prepare(home, work, report)
        if rollback:
            _check(journal["before"] == rollback[1]["after"], "profile_changed")
        if plugin.exists():
            plugin.rename(work / "nyx")
            moved = True
        started = True
        _check(recovery.fingerprint(home, work) == journal["before"], "backup_changed")
        recovery.write(work, journal, "running")
        report["dependencies_may_have_changed"] = not rollback and (modern or report["installed"] != report["target"])
        if rollback:
            recovery.restore(home, work, *rollback)
        elif modern:
            source = install.SOURCE + ("-vector" if report["plugin"] == "vector" else "")
            r = install._run([exe, "plugins", "install", source, "--enable", "--yes-deps", "--ref", sha],
                             env={**os.environ, "HERMES_HOME": str(home)})
            _check(not r.returncode, "plugin_install_failed")
            record = json.loads(_read(plugins / ".install-metadata.json") or b"{}").get("nyx", {})
            _check(record.get("pinned") is True and record.get("revision") == sha and
                   record.get("source") == _REPO + "#" + source.split("/")[-1], "release_mismatch")
            (work / "revision").write_text(sha, encoding="ascii")
            (work / "revision").replace(home / ".nyx-release")
        else:
            if report["installed"] != report["target"]:
                with contextlib.redirect_stdout(io.StringIO()):
                    ok, _ = install.pip_install(runtime[0], [])
                _check(ok, "package_install_failed")
            install.write_shim(str(work / "stage"))
            plugins.mkdir(exist_ok=True)
            (work / "stage/plugins/nyx").rename(plugin)
            if "select_provider" in report["actions"] or "migrate_provider" in report["actions"]:
                result = install._hermes(exe, str(home), "config", "set", "memory.provider", "nyx")
                _check(not result.returncode, "provider_selection_failed")
        _check(_read(home / "nyx.json") == snapshot[home / "nyx.json"], "profile_changed")
        journal["after"] = recovery.fingerprint(home)
        if rollback:
            _check(journal["after"] == rollback[1]["before"], "profile_changed")
        recovery.write(work, journal, "installed")
        _verify(exe, runtime, home, report)
        _check(recovery.fingerprint(home) == journal["after"], "profile_changed")
        recovery.write(work, journal, "verified")
    except BaseException:
        report["verified"] = False
        report["recovery"] = "review_backup"
        if started:
            # Until the staged rollback is placed, only our original plugin
            # has moved. Preserve any intervening edits to the live profile.
            if rollback and "after" not in journal and not os.path.lexists(plugin):
                (work / "nyx").rename(plugin)
                report["recovery"] = "profile_restored"
                raise
            if "after" in journal and recovery.fingerprint(home) != journal["after"]:
                raise Blocked("profile_changed") from None
            if os.path.lexists(plugin):
                plugin.rename(work / "failed-plugin")
            if moved:
                (work / "nyx").rename(plugin)
            for path, data in original.items():
                if _read(path) != data:
                    failed = work / ("failed-" + path.name)
                    if data is None:
                        path.rename(failed)
                    else:
                        if path.exists():
                            shutil.copy2(path, failed)
                        (work / path.name).replace(path)
        report["recovery"] = "profile_restored"
        raise
    finally:
        if report["recovery"] != "review_backup":
            recovery.archive(home, work, report)


def _profile(home):
    explicit = home if home is not None else os.getenv("HERMES_HOME")
    _check(home is None or home, "profile_unavailable")
    profile = Path(explicit or install.default_hermes_home())
    if not explicit:
        active = (_read(profile / "active_profile") or b"").strip()
        _check(active in (b"", b"default"), "specify_active_profile")
    _check(profile.is_absolute(), "profile_unavailable")
    _directory(profile)
    _check(profile.is_dir(), "profile_unavailable")
    return profile


def deploy(home=None, *, apply=False, require_isolated=False):
    report = dict(schema="nyx.setup.v1", target=install._version(), apply=apply, actions=[],
                  require_isolated=require_isolated, verified=False, ok=False, issues=[], warnings=[],
                  recovery="none", dependencies_may_have_changed=False, next_action="review")
    try:
        _check(_VERSION.fullmatch(report["target"]), "unknown_version")
        from .recovery import lock
        profile = _profile(home)
        with lock(profile):
            exe, runtime, snapshot = _plan(profile, report)
            if apply:
                if report["actions"]:
                    _apply(exe, runtime, profile, report, snapshot)
                else:
                    _verify(exe, runtime, profile, report)
                report["next_action"] = "restart_hermes" if report["actions"] else "none"
            else:
                report["next_action"] = "apply" if report["actions"] else "verify"
        report["ok"] = True
    except Blocked as exc:
        report["issues"].append(str(exc))
        if str(exc) == "unfinished_setup":
            report["next_action"] = "inspect_recovery"
    except Exception:
        report["issues"].append("setup_failed")
    return report


def emit(args):
    options = dict(apply=args.apply, require_isolated=args.require_isolated)
    if hasattr(args, "rollback"):
        from .recovery import recover
        report = recover(args.hermes_home, rollback=args.rollback, **options)
    else:
        report = deploy(args.hermes_home, **options)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print("Nyx", report["target"], report["next_action"])
        for code in report["actions"] + report["warnings"] + report["issues"]:
            print("  -", code)
        if report.get("backup"):
            print(report["recovery"], report["backup"])
    return 0 if report["ok"] else 1
