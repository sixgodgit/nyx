"""
hermes nyx … —— Nyx 的命令行，经 Hermes 运行（v7.15.2；v7.16.0 起英文优先，NYX_LANG=zh / nyx.json lang: zh 是中文）

    hermes nyx vault list              # 密钥保险箱：status / list / show v3 [--copy] / delete / gc / rekey / audit
    hermes nyx vault show v3           # 原文打到终端（不经过任何模型、聊天平台、会话记录）
    hermes nyx doctor                  # 自检
    hermes nyx scrub [--apply]         # 已经存下的密钥 / 密码：找出来、原地隐去
    hermes nyx repair                  # 中枢对不上日志时：按内容体检与修复
    hermes nyx import                  # 把以前在 Hermes 里的对话导进来（v7.20.0）
    hermes nyx search 花生 [--since 2026-03 --until 2026-03]   # 找记忆（v7.20.0）
    hermes nyx show m_ab12… / forget … / restore … / edit …   # 看全文、遗忘、救回、改一条（v7.20.0）
    hermes nyx status                  # 版本、数据目录

为什么要有它：新版 Hermes 把 nyx-memory 装在它自己的隔离环境里，系统 Python 里没有 nyx，
`python3 -m nexsandglass.vault` 在那里用不了。Hermes 在 nyx 是当前记忆插件时，从插件目录的 cli.py
载入 register_cli（plugins/memory/__init__.py 的 discover_plugin_cli_commands），注册成 `hermes nyx`。

每次运行 hermes 命令都会载入这个文件来搭 argparse：顶层只用标准库，真正干活的模块在子命令运行时才 import
（import nexsandglass 会把数据目录定死 —— 必须先按当前 profile 的 nyx.json 把 data_dir 落到环境变量）。
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys

def _zh() -> bool:
    """Human-facing language, same rule as nexsandglass.core.lang (NYX_LANG > nyx.json lang > locale),
    without importing nexsandglass: that would fix the data directory before nyx.json is read."""
    v = (os.environ.get("NYX_LANG") or "").strip().lower()
    if not v or v == "auto":
        try:
            import nexsandglass_hermes as nh
            v = str(nh.load_config().get("lang") or "").strip().lower()
        except Exception:
            v = ""
    if v and v != "auto":
        return v.startswith("zh")
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        loc = (os.environ.get(key) or "").strip().lower()
        if loc:
            return loc.startswith("zh")
    return False


def _t(en: str, zh: str) -> str:
    return zh if _zh() else en


TOOLS = {
    "vault": ("nexsandglass.vault", ("secret vault: status / list / show v3 / delete / gc / rekey / audit",
                                     "密钥保险箱：status / list / show v3 / delete / gc / rekey / audit")),
    "doctor": ("nexsandglass.doctor", ("self-check: ✅ / ❌ per item, with the reason", "自检：每一项 ✅ / ❌ + 原因")),
    "scrub": ("nexsandglass.scrub", ("secrets / passwords already stored: find them and hide them in place",
                                     "已经存下来的密钥 / 密码：找出来、原地隐去")),
    "repair": ("nexsandglass.repair", ("when the hub does not match the journal: check and repair by content",
                                       "中枢对不上日志时：按内容体检与修复")),
    "import": ("nexsandglass.history_import", ("import past Hermes conversations (Hermes's side is read-only)",
                                               "把以前在 Hermes 里的对话导进来（Hermes 那边只读）")),
    # v7.20.0：同一个模块的子命令（命令名原样作为第一个参数传过去）
    "search": ("nexsandglass.memory_cli", ("find memories; --since / --until for a date range",
                                           "找记忆；--since / --until 限定日期")),
    "show": ("nexsandglass.memory_cli", ("one memory in full, with what was said around it", "看一条的全文和前后几句")),
    "forget": ("nexsandglass.memory_cli", ("move memories to the quarantine (--now: erase for good)",
                                           "送进隔离区（--now：当场擦掉）")),
    "restore": ("nexsandglass.memory_cli", ("bring forgotten memories back; no id = list the quarantine",
                                            "把忘掉的救回来；不写编号 = 看隔离区")),
    "edit": ("nexsandglass.memory_cli", ("correct a memory (the old one goes to the quarantine)",
                                         "改一条记忆（旧的进隔离区）")),
    "media": ("nexsandglass.media.cli", ("photos, recordings and videos as memories: add / list / show / understand / "
                                         "backends / forget / restore",
                                         "图片、声音、视频的记忆：add / list / show / understand / backends / forget / restore")),
}
_SUBCOMMANDS = {"search", "show", "forget", "restore", "edit"}


def add_status_arguments(parser):
    parser.add_argument("--json", action="store_true", help="emit nyx.status.v1")
    parser.add_argument("--probe-service", action="store_true", help="contact the configured local vault service")
    parser.add_argument("--require-isolated", action="store_true", help="require a verified isolated service")


def register_cli(subparser) -> None:
    subs = subparser.add_subparsers(dest="nyx_command", metavar="{" + ",".join([*TOOLS, "status"]) + "}")
    for name, (_, help_) in TOOLS.items():
        # 后面的参数（含 --json、-h）原样交给那个工具自己的 argparse。光用 REMAINDER 不够：紧跟在子命令后面的
        # --json 会被这一层当成未知选项、一路冒到 hermes 顶层报 unrecognized arguments（实测）。
        # 所以这一层不认任何选项：前缀字符设成一个不会出现的字符，-h 也就不是这里的帮助了
        p = subs.add_parser(name, help=_t(*help_), add_help=False, prefix_chars="\x01")
        p.add_argument("nyx_args", nargs=argparse.REMAINDER)
    status = subs.add_parser("status", allow_abbrev=False, help=_t("version, data directory, vault", "版本、数据目录、保险箱"))
    add_status_arguments(status)
    subparser.set_defaults(func=nyx_command)

def nyx_command(args) -> int:
    name = getattr(args, "nyx_command", None)
    if not name:
        cmds = "{" + ",".join([*TOOLS, "status"]) + "}"
        print(_t(f"usage: hermes nyx {cmds} … (hermes nyx <command> -h for options)",
                 f"用法：hermes nyx {cmds} …（hermes nyx <子命令> -h 看选项）"))
        return 2
    import nexsandglass_hermes as nh
    if name == "status" and any(getattr(args, key, False) for key in ("json", "probe_service", "require_isolated")):
        from nexsandglass import status
        return status.emit(args, nh.hermes_home() or "")
    data_dir = nh.apply_data_dir()             # 当前 Hermes profile 的 nyx.json 里的 data_dir
    cfg = nh.load_config()
    # 当前 profile 的设置只在这次命令里生效（core/settings.py；不写 os.environ —— v7.17.0）。环境变量 > nyx.json。
    # NYX_VIA_HERMES：工具输出里的「下一步」提示写成 hermes nyx …
    env = {"NYX_VIA_HERMES": "1"}
    env.update({e: str(cfg[k]) for k, e in (("vault", "NYX_VAULT"), ("vault_reveal", "NYX_VAULT_REVEAL"),
                                             ("vault_kinds", "NYX_VAULT_KINDS"), ("lang", "NYX_LANG"),
                                             ("media_image_cmd", "NYX_MEDIA_IMAGE_CMD"),
                                             ("media_audio_cmd", "NYX_MEDIA_AUDIO_CMD"),
                                             ("media_video_cmd", "NYX_MEDIA_VIDEO_CMD"),
                                             ("media_max_mb", "NYX_MEDIA_MAX_MB"),
                                             ("media_copy", "NYX_MEDIA_COPY")) if cfg.get(k)})
    from nexsandglass.core import settings
    with settings.scope(env):
        if name == "status":
            from nexsandglass.core.sandglass_paths import __version__
            print(f"nyx-memory {__version__} · Python {sys.executable}\n"
                  + _t(f"data directory {data_dir}", f"数据目录 {data_dir}"))
            from nexsandglass import vault
            return vault.main(["status"])
        mod = importlib.import_module(TOOLS[name][0])
        rest = list(getattr(args, "nyx_args", None) or [])
        rc = mod.main(([name] if name in _SUBCOMMANDS else []) + rest)
        return rc if isinstance(rc, int) else 0


nexsandglass_command = nyx_command             # memory.provider 写的是旧名 nexsandglass 时 Hermes 找这个名字
