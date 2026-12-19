"""Profile transaction journal. Never rewind a shared Python environment or data store."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from . import deploy as d
from .deploy import Blocked, _check, _directory, _plugin, _read

_SCHEMA = "nyx.setup-snapshot.v1"


@contextmanager
def lock(home):
    # The directory lock survives renames in the profile and needs no lock file.
    if os.name != "posix":
        yield  # setup still has exclusive mkdir; no automated recovery here
        return
    import fcntl
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked("setup_busy") from None
        yield
    finally:
        os.close(fd)


def files(home):
    return [home / "config.yaml", home / "plugins/.install-metadata.json", home / ".nyx-release"]


def _digest(path):
    data = _read(path)
    if data is None:
        return None
    return [hashlib.sha256(data).hexdigest(), stat.S_IMODE(path.stat().st_mode)]


def fingerprint(home, snapshot=None, plugin=None):
    """Cover only managed files. Bind to the original profile and its Nyx settings."""
    _directory(home / "plugins")
    plugin = plugin or (snapshot / "nyx" if snapshot else home / "plugins/nyx")
    kind, version = _plugin(plugin)
    profile = home.stat()
    return dict(profile=[profile.st_dev, profile.st_ino, profile.st_uid],
                settings=_digest(home / "nyx.json"),
                files={p.name: _digest(snapshot / p.name if snapshot else p) for p in files(home)},
                kind=kind, version=version,
                plugin={p.name: _digest(p) for p in plugin.iterdir()
                        if p.name != "__pycache__"} if version else {})


def write(work, journal, phase):
    journal["phase"] = phase
    tmp = work / "transaction.tmp"
    with tmp.open("x", encoding="ascii") as f:
        json.dump(journal, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(work / "transaction.json")


def prepare(home, work, report):
    journal = dict(schema=_SCHEMA, before=fingerprint(home), installer=report["installer"],
                   installed=report["installed"], provider=report["provider"], target=report["target"],
                   isolated=report["require_isolated"])
    write(work, journal, "prepared")
    return journal


def archive(home, work, report):
    backup = Path(tempfile.mkdtemp(prefix=".nyx-backup-", dir=home))
    work.rename(backup / "snapshot")
    report["backup"] = backup.name


def _private(path):
    _directory(path)
    _check(path.is_dir() and path.stat().st_uid == os.geteuid()
           and not path.stat().st_mode & 0o077, "unsafe_backup")


def _load(work):
    _private(work)
    raw = _read(work / "transaction.json")
    _check(raw, "untracked_backup")
    journal = json.loads(raw)
    _check(journal["schema"] == _SCHEMA and journal["installer"] in ("hermes", "legacy")
           and type(journal["isolated"]) is bool and d._VERSION.fullmatch(journal["target"]),
           "invalid_backup")
    return journal


def _stage(home, source, stage):
    """Never bring back bytecode or arbitrary contents from a backup."""
    stage.mkdir(mode=0o700)
    for path in files(home):
        old = source / path.name
        if _read(old) is not None:
            shutil.copy2(old, stage / path.name)
    (stage / "nyx").mkdir(mode=0o700)
    for path in (source / "nyx").iterdir():
        if path.name != "__pycache__":
            shutil.copy2(path, stage / "nyx" / path.name)


def restore(home, work, source, journal):
    stage = work / "restore"
    _stage(home, source, stage)
    _check(fingerprint(home, stage) == journal["before"], "backup_changed")
    _check(not os.path.lexists(home / "plugins/nyx") and
           fingerprint(home, plugin=work / "nyx") == journal["after"], "profile_changed")
    (stage / "nyx").rename(home / "plugins/nyx")
    for path in files(home):
        old = stage / path.name
        if old.exists():
            old.replace(path)
        elif path.exists():
            path.rename(work / ("displaced-" + path.name))


def _rollback(home, name, report):
    _check(re.fullmatch(r"\.nyx-backup-[a-z0-9_]{8}", name), "invalid_backup_name")
    _private(home / name)
    source = home / name / "snapshot"
    journal = _load(source)
    _check(journal["phase"] == "verified", "unverified_backup")
    before, after = journal["before"], journal["after"]
    _check(fingerprint(home, source) == before, "backup_changed")
    _check(fingerprint(home) == after, "profile_changed")
    # Only official, compatible >=version,<8 entry points can use a newer host
    # package. No shim, fresh-install undo, user provider switch or pip downgrade.
    _check(journal["installer"] == "hermes" and before["kind"] == after["kind"]
           and before["kind"] in ("standard", "vector")
           and journal.get("provider") == "nyx", "manual_rollback_required")
    report["require_isolated"] |= journal["isolated"]
    exe, runtime, snapshot = d._plan(home, report)
    current = report["installed"]
    _check(report["installer"] == "hermes" and report["provider"] == "nyx"
           and current == journal["target"] and current.startswith("7.")
           and (7, 32, 0) <= tuple(map(int, before["version"].split(".")))
           <= tuple(map(int, current.split("."))), "incompatible_runtime")
    report.update(target=current, plugin_target=before["version"], risk="confirmation_required",
                  actions=["restore_profile"], next_action="confirm_profile_rollback")
    if report["apply"]:
        d._apply(exe, runtime, home, report, snapshot, rollback=(source, journal))
        report.update(next_action="restart_hermes", recovery="profile_rolled_back")


def _resume(home, report):
    work = home / ".nyx-installing"
    if not os.path.lexists(work):
        d._preflight(home, report["require_isolated"], report)
        report.update(risk="safe", next_action="none")
        return
    journal = _load(work)
    report["require_isolated"] |= journal["isolated"]
    d._preflight(home, report["require_isolated"], report)
    phase = journal["phase"]
    _check(phase in ("prepared", "installed", "verified"), "manual_recovery_required")
    plugin = home / "plugins/nyx"
    moved = os.path.lexists(work / "nyx")
    before = journal["before"]
    original = plugin if not moved and phase == "prepared" else None
    _check(fingerprint(home, work, original) == before, "backup_changed")
    if phase == "prepared":
        _check(not moved or not os.path.lexists(plugin), "profile_changed")
        _check(fingerprint(home, plugin=work / "nyx" if moved else plugin) == before, "profile_changed")
        report.update(actions=["restore_plugin"] if moved else ["archive_preparation"],
                      risk="safe", next_action="apply")
        if report["apply"]:
            if moved:
                (work / "nyx").rename(plugin)
            report.update(recovery="profile_restored", next_action="rerun_setup")
    else:
        _check(fingerprint(home) == journal["after"], "profile_changed")
        _check(journal["installer"] == "hermes" or not report["require_isolated"],
               "host_cannot_verify_isolation")
        report.update(target=journal["target"], installer=journal["installer"],
                      plugin_target=journal["after"]["version"], actions=["verify_and_finish"],
                      risk="safe", next_action="apply")
        if report["apply"]:
            exe, py = d.install.find_hermes()
            _check(exe, "hermes_not_found")
            with tempfile.TemporaryDirectory() as scratch:
                runtime = d._runtime(exe, py, scratch)
            d._verify(exe, runtime, home, report)
            _check(fingerprint(home) == journal["after"], "profile_changed")
            if phase != "verified":
                write(work, journal, "verified")
            report.update(recovery="setup_completed", next_action="restart_hermes")
    if report["apply"]:
        archive(home, work, report)


def recover(home=None, *, rollback=None, apply=False, require_isolated=False):
    report = dict(schema="nyx.recover.v1", target=d.install._version(), apply=apply, actions=[],
                  require_isolated=require_isolated, verified=False, ok=False, issues=[], warnings=[],
                  recovery="none", risk="blocked", dependencies_may_have_changed=False, next_action="review")
    try:
        _check(os.name == "posix", "manual_recovery_required")
        profile = d._profile(home)
        with lock(profile):
            d._snapshot(profile)
            _check(not d.install.legacy_dirs(str(profile)), "duplicate_plugins")
            if rollback is not None:
                _rollback(profile, rollback, report)
            else:
                _resume(profile, report)
        report["ok"] = True
    except Blocked as exc:
        report["issues"].append(str(exc))
    except Exception:
        report["issues"].append("recovery_failed")
    if not report["ok"]:
        report.update(risk="blocked", next_action="review", verified=False)
    return report
