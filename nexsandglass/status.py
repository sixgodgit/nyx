"""Deployment preflight for agents. The report contains only allowlisted facts."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import sys

from .core import secret_vault, settings, vault_client
from .core.lang import t
from .core.sandglass_paths import __version__
from .core.store_context import StoreContext
from .core.vault_model import ModelRoute
from .core.vault_custody import HOLD_SECONDS

SCHEMA = "nyx.status.v1"
_MAX_CONFIG = 1 << 20


def _environment():
    system = {"linux": "linux", "win32": "windows", "darwin": "macos"}.get(sys.platform, "other")
    container = False
    manager = "unknown"
    if system == "linux":
        container = bool(os.getenv("container") or os.path.exists("/.dockerenv")
                         or os.path.exists("/run/.containerenv"))
        try:
            init = Path("/proc/1/comm").read_text(encoding="ascii").strip()
            manager = "systemd" if init == "systemd" and os.path.isdir("/run/systemd/system") else "unconfirmed"
        except (OSError, UnicodeError):
            pass
    return {
        "os": system,
        "python": ".".join(map(str, sys.version_info[:3])),
        "virtualenv": sys.prefix != sys.base_prefix,
        "container_hint": container,
        "init": manager,
        "effective_root": os.geteuid() == 0 if hasattr(os, "geteuid") else None,
        "hermes_on_path": shutil.which("hermes") is not None,
        "systemctl_on_path": shutil.which("systemctl") is not None,
    }


def _config(home):
    if home is None:
        return {}, "standalone"
    if not home or not os.path.isabs(home) or not os.path.isdir(home):
        return {}, "profile_unavailable"
    path = Path(home) / "nyx.json"
    try:
        info = path.stat()
    except FileNotFoundError:
        return ({}, "invalid") if path.is_symlink() else ({}, "defaults")
    except OSError:
        return {}, "unreadable"
    if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_CONFIG:
        return {}, "invalid"
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_CONFIG + 1)
        if len(raw) > _MAX_CONFIG:
            return {}, "invalid"
        cfg = json.loads(raw.decode("utf-8"))
        if not isinstance(cfg, dict):
            return {}, "invalid"
        if "data_dir" in cfg and (not isinstance(cfg["data_dir"], str) or "\0" in cfg["data_dir"]):
            return {}, "invalid"
        if not isinstance(cfg.get("vault", "off"), (bool, str, int)):
            return {}, "invalid"
        owners = cfg.get("owner_ids", "")
        if not isinstance(owners, (list, str)) or (isinstance(owners, list) and
                any(type(o) not in (str, int) for o in owners)):
            return {}, "invalid"
        return cfg, "loaded"
    except OSError:
        return {}, "unreadable"
    except (ValueError, RecursionError):
        return {}, "invalid"


def _directory(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        if path.is_symlink():
            return "invalid"
        for parent in path.parents:
            if parent.exists():
                return "new" if parent.is_dir() and os.access(parent, os.W_OK | os.X_OK) else "unwritable"
        return "unavailable"
    except OSError:
        return "unavailable"
    if not stat.S_ISDIR(info.st_mode):
        return "invalid"
    return "existing" if os.access(path, os.R_OK | os.W_OK | os.X_OK) else "unwritable"


def _key_state(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unavailable"
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return "unsafe"
    if os.name == "posix" and (info.st_mode & 0o077 or info.st_uid != os.geteuid()):
        return "unsafe"
    return "present"


def _probe(home, target):
    """Use the same bounded, peer-authenticated transport as a real client."""
    try:
        reply = vault_client.request("doctor")
        uid = int(target.split(":", 1)[0])
        client, admin = reply["client_uid"], reply["admin_uid"]
        route = ModelRoute.from_policy(reply["policy"])
        if (reply["backend"] != "service" or route.profile != os.path.realpath(home)
                or type(client) is not int or type(admin) is not int or client != os.geteuid()
                or len({uid, client, admin}) != 3
                or any(not 0 < n < 4294967295 or n == 65534 for n in (uid, client, admin))
                or type(reply["hold_seconds"]) is not int or reply["hold_seconds"] < HOLD_SECONDS):
            return "rejected"
        return "verified"
    except vault_client.Unavailable:
        return "unavailable"
    except Exception:
        return "rejected"


def _vault(report, home, probe):
    issues = report["issues"]
    backend = os.getenv("NYX_VAULT_BACKEND", "").strip().lower() or "auto"
    service = vault_client.configured()
    enabled = secret_vault.level() == "on"
    v = report["vault"]
    v.update(enabled=enabled, requested_backend="service" if service else
             backend if backend in ("auto", "file", "keyring") else "invalid")
    if backend not in ("auto", "file", "keyring", "service") or (service and backend in ("file", "keyring")):
        issues.append("backend_conflict")
    if settings.get("NYX_VAULT", "off").strip().lower() not in ("on", "yes", "true", "1", "off", "no", "false", "0"):
        issues.append("invalid_vault_setting")
    db = Path(secret_vault.db_path())
    local_db = any(os.path.lexists(str(db) + suffix) for suffix in ("", "-wal", "-shm", "-journal"))
    key = _key_state(Path(secret_vault.key_path()))
    if key == "absent" and (service or home):
        # The host may have bound this profile as its primary store at startup.
        base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        key = _key_state(base / "nyx" / "vault.key")
    v.update(local_database=local_db, key_file=key)
    if service:
        target = os.environ.get("NYX_VAULT_SERVICE", "")
        v["service"] = "unchecked"
        if not enabled:
            issues.append("service_disabled")
        if sys.platform != "linux" or not hasattr(socket, "SO_PEERCRED"):
            issues.append("unsupported_service_host")
        if not home:
            issues.append("missing_profile")
        if not re.fullmatch(r"[1-9][0-9]{0,9}:[A-Za-z0-9_-]{1,48}", target):
            issues.append("invalid_service_target")
        else:
            uid = int(target.split(":")[0])
            if uid in (65534, getattr(os, "geteuid", lambda: None)()) or uid >= 4294967295:
                issues.append("invalid_service_target")
        if (local_db or key != "absent" or os.getenv("NYX_VAULT_KEY") or os.getenv("NYX_VAULT_MODEL_API_KEY")):
            issues.append("client_has_local_material")
        if not report["hermes"]["owners_configured"]:
            issues.append("missing_owner_ids")
        if issues:
            v["service"] = "blocked"
        elif probe:
            v["service"] = _probe(home, target)
            if v["service"] != "verified":
                issues.append("service_" + v["service"])
        return
    if key in ("unsafe", "unavailable"):
        issues.append("check_key_permissions")
    if enabled:
        crypto = importlib.util.find_spec("cryptography") is not None
        keyring = importlib.util.find_spec("keyring") is not None
        v.update(cryptography_discoverable=crypto, keyring_discoverable=keyring)
        if not ((crypto and backend in ("file", "auto")) or (keyring and backend in ("keyring", "auto"))):
            issues.append("missing_vault_dependency")
        if local_db and key == "absent" and not os.getenv("NYX_VAULT_KEY"):
            if backend == "file":
                issues.append("check_existing_key")
            elif backend == "auto":
                report["warnings"].append("existing_backend_unknown")


def _next(report):
    """Fixed action codes only. No configuration text becomes executable advice."""
    problems = report["issues"]
    if "client_has_local_material" in problems or "check_existing_key" in problems:
        return "preserve_vault_and_review", "operator"
    if "check_profile_config" in problems or "missing_profile" in problems:
        return "review_profile", "operator"
    if "check_data_directory" in problems or "check_key_permissions" in problems:
        return "review_permissions", "operator"
    if "missing_vault_dependency" in problems and not report["requires_isolation"]:
        return "review_dependencies", "operator"
    if "service_unavailable" in problems or "service_rejected" in problems:
        return "review_service", "administrator"
    if problems == ["isolation_not_verified"] and report["vault"]["service"] == "not_configured":
        if report["environment"]["os"] == "linux":
            return "plan_isolated_service", "administrator"
        return "review_platform_support", "operator"
    if problems:
        return "review_issues", "operator"
    if report["vault"]["service"] == "unchecked":
        return "probe_service", "none"
    if report["warnings"]:
        return "review_warnings", "operator"
    if report["storage"]["directory"] == "new":
        return "prepare_store", "operator"
    return "verify_runtime", "none"


def inspect(*, home=None, probe_service=False, require_isolated=False):
    """Observe one explicitly selected profile. Never open memory or vault databases."""
    report = {"schema": SCHEMA, "version": __version__, "environment": _environment(),
              "hermes": {"config": "unknown", "owners_configured": False},
              "storage": {"directory": "unchecked", "source": "unknown"},
              "vault": {"service": "not_configured"}, "issues": [], "warnings": [],
              "requires_isolation": require_isolated,
              "unverified": ["memory_integrity", "provider_active", "approval_ui", "model_delivery", "voice_recall"]}
    issues = report["issues"]
    try:
        cfg, state = _config(home)
        report["hermes"]["config"] = state
        if state not in ("loaded", "defaults", "standalone"):
            issues.append("check_profile_config")
        else:
            owners = cfg.get("owner_ids", os.getenv("NYX_OWNER_IDS", ""))
            if isinstance(owners, str):
                owners = re.split(r"[,，\s]+", owners)
            report["hermes"]["owners_configured"] = any(
                (isinstance(o, str) and o.strip()) or type(o) is int for o in owners)
            override = os.getenv("NEXSANDBASE_HOME")
            configured = cfg.get("data_dir")
            root = Path(override or configured or "~/.neurobase").expanduser().absolute()
            directory = _directory(root)
            report["storage"] = {"directory": directory, "source": "environment" if override else
                                 "profile" if configured else "default"}
            if directory not in ("new", "existing"):
                issues.append("check_data_directory")
            if override and configured and root.resolve() != Path(configured).expanduser().resolve():
                report["warnings"].append("environment_overrides_profile")
            if not issues:
                store = StoreContext(str(root), profile_id=home or "", settings={"NYX_VAULT": str(cfg.get("vault", "off"))})
                with store.bind():
                    _vault(report, home, probe_service or require_isolated)
    except Exception:
        issues.append("inspection_failed")
    service = report["vault"]["service"]
    if service == "unchecked":
        report["warnings"].append("service_not_probed")
    if require_isolated and service != "verified":
        issues.append("isolation_not_verified")
    elif probe_service and service == "not_configured" and not issues:
        issues.append("service_not_configured")
    report["ok"] = not issues
    report["next_action"], report["review_by"] = _next(report)
    return report


def emit(args, home=None):
    report = inspect(home=home, probe_service=args.probe_service, require_isolated=args.require_isolated)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print(t("Nyx deployment preflight", "Nyx 部署预检"), report["version"])
        print(t("Data directory", "数据目录"), report["storage"]["directory"])
        print(t("Vault service", "保险箱服务"), report["vault"]["service"])
        for code in report["issues"] + report["warnings"]:
            print("  -", code)
        steps = {
            "review_profile": ("Check the selected Hermes profile.", "请核对 Hermes 档案和配置文件。"),
            "review_permissions": ("Check file permissions.", "请核对数据目录及密钥文件权限。"),
            "preserve_vault_and_review": ("Keep the existing vault and keys. Review migration first.",
                                          "请保留原库和密钥，先核对迁移情况。"),
            "review_dependencies": ("Check the selected encryption backend.", "请检查选定的加密后端。"),
            "review_service": ("Have the administrator check the vault service.", "请管理员核查保险箱服务。"),
            "plan_isolated_service": ("An administrator must configure the isolated service.",
                                      "系统级隔离需要管理员配置独立服务。"),
            "review_platform_support": ("Review platform support for isolation.", "请核对系统是否支持隔离服务。"),
            "review_issues": ("Resolve the reported issues before deployment.", "请在部署前处理上面的问题。"),
            "review_warnings": ("Confirm the active configuration.", "请核对实际生效的配置。"),
            "probe_service": ("Check the service with --probe-service.", "请加 --probe-service 核验服务。"),
            "prepare_store": ("Confirm the new store location before setup.", "请在安装前确认新数据目录。"),
            "verify_runtime": ("Verify the active memory provider and recall.", "请验证运行中的记忆提供方和召回。"),
        }
        print(t(*steps[report["next_action"]]))
    return 0 if report["ok"] else 1
