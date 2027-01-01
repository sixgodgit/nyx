"""
NexSandglass MemoryProvider — Hermes Agent 官方记忆提供器接口实现
==================================================================
让 Hermes 使用 Nyx（NexSandglass）作为外置记忆，与 Honcho / Mem0 / Hindsight 走同一套
``agent.memory_provider.MemoryProvider`` 契约（v7.12 起按官方签名实现）。

零 API Key、零外部依赖——纯本地驱动。Nyx 独有、同类 provider 没有的：
  - 双时态事实：「现在是什么」与「第 K 天时我以为是什么」分开回答（nyx_belief）
  - 写入时绑定来源与信任：工具 / 委派 / 机器人的话不会被当成主人的话（宿主传 turn_author 时，再按 owner_ids 区分参与者；
    Hermes 目前不传发言人，那里按单人使用）
  - 两段式遗忘：agent 只能把记忆送进隔离区，保留期内可还原；永久擦除只留给主人（CLI）

生命周期（MemoryManager 驱动）：
  initialize → system_prompt_block（静态画像）→ 每轮 prefetch（按本轮问题召回）
  → sync_turn（MemoryManager 已放在串行后台线程里调用）→ 工具调用 → shutdown
"""
from __future__ import annotations

import functools
from contextvars import ContextVar
import json
import logging
import math
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, replace
from typing import Any, Dict, List, NamedTuple, Optional

from nexsandglass.core import hints as _hints
from nexsandglass.core import secret_filter as _secret
from nexsandglass.core import secret_vault as _vault
from nexsandglass.core import vault_model as _vault_model

# 条件导入——兼容赫姆斯环境和独立运行时
try:
    from agent.memory_provider import MemoryProvider
except ImportError:
    class MemoryProvider:  # 与官方 ABC 同名同签名的可选钩子默认值（独立运行 / 测试用）
        pre_compress_checkpoint_api_version = 1

        def unavailable_reason(self) -> str: return ""
        def system_prompt_block(self) -> str: return ""
        def prefetch(self, query, *, session_id=""): return ""
        def queue_prefetch(self, query, *, session_id=""): return None
        def recall_status(self): return None
        def sync_turn(self, user_content, assistant_content, *, session_id="",
                      messages=None, turn_author=None): return None
        def handle_tool_call(self, tool_name, args, **kwargs): raise NotImplementedError(tool_name)
        def shutdown(self): return None
        def on_turn_start(self, turn_number, message, **kwargs): return None
        def identity_signature(self): return {}
        def on_session_end(self, messages): return None
        def on_session_switch(self, new_session_id, *, parent_session_id="", reset=False,
                              rewound=False, **kwargs): return None
        def on_pre_compress(self, messages): return ""
        def on_delegation(self, task, result, *, child_session_id="", **kwargs): return None
        def get_config_schema(self): return []
        def save_config(self, values, hermes_home): return None
        def on_memory_write(self, action, target, content, metadata=None): return None
        def backup_paths(self): return []

try:
    from agent.memory_provider import RecallStatus
except ImportError:
    @dataclass(frozen=True)
    class RecallStatus:
        provider_label: str
        count: int
        glyph: str = "🧠"

try:
    from agent.memory_provider import is_trivial_prompt
except ImportError:
    _TRIVIAL = re.compile(
        r"^(yes|no|ok|okay|sure|thanks|thank you|y|n|hi|hey|hello|continue|go ahead|done|next|"
        r"好|好的|嗯|嗯嗯|行|可以|谢谢|收到|继续|对|是的|没问题)[\s!?.。！？~，,]*$", re.I)

    def is_trivial_prompt(text) -> bool:
        s = (text or "").strip()
        return not s or s.startswith("/") or bool(_TRIVIAL.match(s))

try:
    from tools.registry import tool_error
except ImportError:
    def tool_error(msg): return json.dumps({"error": msg}, ensure_ascii=False)

from nexsandglass.core import settings as _settings, voice_archive, context_delivery
from nexsandglass.core.lang import t as _t

logger = logging.getLogger(__name__)

# 给模型看的文字一律英文（v7.16.0）；给人看的（hermes memory setup 的说明）走 core/lang.t
# 偏移方向标签（system_prompt_block / prefetch 共用）
_OFFSET_LABELS = {"frugal": "saving", "spend": "spending", "drift": "drifting"}


def _mood(entropy: float) -> str:
    return "steady" if entropy < 0.5 else ("variable" if entropy < 1.0 else "turbulent")

# agent 一次最多送进隔离区的条数；更大的范围交给主人用 CLI 做
_FORGET_MAX = 20
_PREFETCH_TOKENS_DEFAULT = 600
_VOICE_CONTEXT_MAX_CHARS = 4000
_VOICE_READY_TIMEOUT_S = 1.0
_VOICE_RECALL_MAX_UTF8_BYTES = 4000
_VOICE_RECALL_MAX_TIMEOUT_S = 3.0
_WRITE_CONTEXTS = ("", "primary")


class _VoiceTurn(NamedTuple):
    call_id: str
    turn_id: str
    revision: int
    previous_revision: int | None = None

    def validate(self, session_id):
        from uuid import UUID
        for value in (self.call_id, self.turn_id):
            if not isinstance(value, str) or len(value) != 36:
                raise ValueError("invalid voice turn ID")
            uid = UUID(value)
            if uid.version != 4 or str(uid) != value:
                raise ValueError("invalid voice turn UUID")
        if session_id != "conduit-voice:" + self.call_id:
            raise ValueError("voice call scope mismatch")
        if type(self.revision) is not int or not 1 <= self.revision < 2**53:
            raise ValueError("invalid voice revision")
        prior = self.previous_revision
        if prior is not None and (type(prior) is not int or not 1 <= prior < self.revision):
            raise ValueError("invalid previous voice revision")


class _VoiceCursor(NamedTuple):
    turn: _VoiceTurn
    focus_id: str | None
    expires: float
    request_id: str | None = None


class _VoiceRead(NamedTuple):
    deadline: float
    epoch: object
    cursors: dict
    turn: _VoiceTurn | None
    prior: _VoiceCursor | None

    def current(self, provider):
        # Called with the short admission lock, never while waiting for I/O.
        if (not provider._voice_recall_open or self.epoch is not provider._voice_recall_epoch
                or self.cursors is not provider._voice_cursors):
            return False
        if self.turn is None:
            return True
        cursor = self.cursors.get(self.turn.call_id)
        return cursor is not None and cursor.turn is self.turn


_VOICE_READ: ContextVar[_VoiceRead | None] = ContextVar("nyx_voice_read", default=None)


def _voice_query(query):
    if not isinstance(query, str):
        raise TypeError("query must be text")
    if len(query) > 2000:
        raise ValueError("query is longer than 500 normalized characters")
    query = " ".join(query.split())
    if len(query) > 500:
        raise ValueError("query is longer than 500 normalized characters")
    return query


def _voice_recall_limits(max_utf8_bytes, timeout_seconds):
    if type(max_utf8_bytes) is not int or not 0 <= max_utf8_bytes <= _VOICE_RECALL_MAX_UTF8_BYTES:
        raise ValueError("max_utf8_bytes must be an integer between 0 and 4000")
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or not 0 <= timeout_seconds <= _VOICE_RECALL_MAX_TIMEOUT_S):
        raise ValueError("timeout_seconds must be finite and between 0 and 3")
    return max_utf8_bytes, float(timeout_seconds)


from nexsandglass.core import recording as _recording  # noqa: E402

# 每个会话最近几轮写进去的 mem_id（/nyx forget-last 用；只在这个进程里，重启就没了 —— 那时按中枢里最新的几条算）
_RECENT_TURNS: Dict[str, "deque"] = {}
_INFLIGHT: Dict[str, int] = {}
_TURNS_LOCK = threading.Lock()


def _turn_begin(session_id: str) -> None:
    with _TURNS_LOCK:
        _INFLIGHT[session_id] = _INFLIGHT.get(session_id, 0) + 1


def _turn_end(session_id: str, mem_ids: List[str]) -> None:
    from collections import deque
    with _TURNS_LOCK:
        _INFLIGHT[session_id] = max(0, _INFLIGHT.get(session_id, 0) - 1)
        if mem_ids:
            _RECENT_TURNS.setdefault(session_id, deque(maxlen=50)).append(list(mem_ids))


def recent_turns(session_id: str, n: int, wait: float = 3.0) -> List[List[str]]:
    """这个会话最近 n 轮写进去的 mem_id（新的在前）。还有一轮正在写，就最多等 wait 秒。"""
    deadline = time.time() + max(0.0, wait)
    while time.time() < deadline:
        with _TURNS_LOCK:
            if not _INFLIGHT.get(session_id):
                break
        time.sleep(0.05)
    with _TURNS_LOCK:
        turns = list(_RECENT_TURNS.get(session_id) or [])
    return list(reversed(turns))[:max(0, n)]


def _fn(name: str, description: str, properties: dict, required: list = None) -> dict:
    schema = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "parameters": schema}


# ══════════════════════════════════════════════════════════
# 工具方法——官方格式 {"name", "description", "parameters"}
# ══════════════════════════════════════════════════════════

_TOOL_SCHEMAS = [
    _fn("nyx_search", "Search the user's long-term memory (full-text, inverted index, entity and semantic search, "
        "fused). Each result has an id, the date it was said and who said it (user / assistant / another source). "
        "since / until (YYYY-MM-DD, YYYY-MM or YYYY, both inclusive) keep only what was said in that period, e.g. "
        "since=2026-03, until=2026-03 for March. Results from sources other than the user carry an "
        "\"(unverified · source: …)\" tag. Texts longer than 300 characters are cut (more: true): nyx_read gives the "
        "whole text and what was said around it.",
        {"query": {"type": "string", "description": "What to search for (may be empty when since / until is given)"},
         "limit": {"type": "integer", "default": 10},
         "since": {"type": "string", "description": "YYYY-MM-DD, YYYY-MM or YYYY (inclusive)"},
         "until": {"type": "string", "description": "YYYY-MM-DD, YYYY-MM or YYYY (inclusive)"}}, ["query"]),
    _fn("sandglass_recent", "The most recent N memories, newest first, with dates. since / until (YYYY-MM-DD, "
        "YYYY-MM or YYYY, inclusive) give the most recent ones within that period instead.",
        {"n": {"type": "integer", "default": 10},
         "since": {"type": "string", "description": "YYYY-MM-DD, YYYY-MM or YYYY (inclusive)"},
         "until": {"type": "string", "description": "YYYY-MM-DD, YYYY-MM or YYYY (inclusive)"}}),
    _fn("nyx_read", "Read one memory in full: the whole text, when it was said, who said it, and the lines said just "
        "before and after it. Use it when a search result was cut off (more: true) or you need the context around it.",
        {"id": {"type": "string", "description": "The id from nyx_search or sandglass_recent"},
         "around": {"type": "integer", "default": 3, "description": "How many lines before and after (0-10)"}},
        ["id"]),
    _fn("sandglass_offset", "The user's current decision drift (offset): which way recent decisions lean, as a percentage and direction.", {}),
    _fn("fact_store", "Structured fact store with trust scores. action=add stores a fact; search finds facts; "
        "probe lists trust scores for an entity; reason returns the best-supported memory for an entity.",
        {"action": {"type": "string", "enum": ["add", "search", "probe", "reason"]},
         "content": {"type": "string", "description": "The fact to store"},
         "category": {"type": "string", "default": "general"},
         "query": {"type": "string"},
         "entity": {"type": "string"}}, ["action"]),
    _fn("fact_feedback", "Mark a recalled memory as helpful or not (adjusts its trust score).",
        {"line_num": {"type": "integer"}, "helpful": {"type": "boolean"}},
        ["line_num", "helpful"]),
    _fn("sandglass_echo", "Recent sentiment trend in the user's messages (positive / negative / neutral).", {}),
    _fn("nyx_belief",
        "Bi-temporal facts about the user (where they live, what they use, employer, job title, email, phone, "
        "likes, dislikes). By default returns what is believed now; as_of=DATE → what was true on that day; "
        "known_at=DATE → what was believed at that time; history=true → how the fact and the belief changed. "
        "Use it for \"where do I live now / where did I work before / when did that change\". "
        "Facts about the user's family and friends are kept under their own subject, e.g. \"user's mother\", "
        "\"user's daughter\", \"user's boyfriend\".",
        {"subject": {"type": "string", "default": "user"},
         "relation": {"type": "string",
                      "enum": ["lives_in", "uses", "employer", "job_title", "email", "phone", "likes", "dislikes"]},
         "as_of": {"type": "string", "description": "YYYY-MM-DD"},
         "known_at": {"type": "string", "description": "YYYY-MM-DD"},
         "history": {"type": "boolean", "default": False}}),
    _fn("nyx_forget",
        "Forget memories: they move to a quarantine and can be restored with nyx_restore until the retention period "
        "ends (agents cannot erase permanently). Call once without confirm to preview, then again with confirm=true. "
        "Use only when the user explicitly asks to forget something.",
        {"contains": {"type": "string", "description": "Exact substring of the memory text (at least 2 characters)"},
         "mem_id": {"type": "string"},
         "reason": {"type": "string"},
         "confirm": {"type": "boolean", "default": False}}),
    _fn("nyx_restore", "Restore a forgotten memory from the quarantine, unchanged (while it is still there).",
        {"mem_id": {"type": "string"}}, ["mem_id"]),
    _fn("nyx_quarantine", "List the quarantine: forgotten memories that can still be restored (40-character preview) and when each expires.",
        {"limit": {"type": "integer", "default": 20}}),
    _fn("nyx_health",
        "Nyx self-check: hub vs journal consistency, full-text / inverted / semantic indexes, erasure integrity, "
        "quarantine expiry, rule poisoning. Each check reports ok and a reason. Call it when the user asks whether "
        "memory is working, or when the system prompt shows a Nyx health warning.",
        {"quick": {"type": "boolean", "default": False,
                   "description": "true = semantic index only (fast); false = everything (scans the whole journal)"}}),
]

_WRITE_TOOLS = {"fact_feedback", "nyx_forget", "nyx_restore"}

# 密钥保险箱（v7.15.0，NYX_VAULT=on 才出现）。原文永远不进这两个工具的描述 / 列表；取回规则见 docs/secret-vault.md
_VAULT_TOOL_SCHEMAS = [
    _fn("nyx_secret_list",
        "List the secrets kept in the vault: id (v3), kind, last 4 characters, date saved, and the surrounding context. "
        "**Never includes the secret itself.** When the user asks for \"that token / key / password I gave you\", "
        "use this first to find which entry it is.",
        {"query": {"type": "string", "description": "Optional filter by kind or context, e.g. HF, GitHub, wifi"}}),
    _fn("nyx_secret_reveal",
        "Hand a stored secret back to the user. Call only when the user explicitly asked for it in this turn; "
        "the user has to confirm. When it returns queued, the secret does not pass through you: put the returned "
        "handle in your reply verbatim and nyx swaps it in before sending. Never guess, reconstruct or repeat a secret.",
        {"id": {"type": "string", "description": "Entry id, e.g. v3"}}, ["id"]),
]

_PRIVATE_VAULT_APPROVAL_SECONDS = 120

_PRIVATE_VAULT_TOOL_SCHEMAS = [
    _fn("nyx_secret_list", "List vault entry IDs without showing values or metadata.", {}),
    _fn("nyx_secret_verify",
        "Run the user's exact 'verify v3 jwt' or '核验 v3 jwt' request through an approved private model. "
        "Only a format verdict comes back. This does not test whether a credential is accepted by its issuer.",
        {"id": {"type": "string"}, "format": {"type": "string", "enum": list(_vault_model.FORMATS)}},
        ["id", "format"]),
]


# 主人这一轮的原话要像在要密钥（闸门 2）：防召回内容、网页、文件里埋的提示注入让 agent 自己去取
_ASK_VERB = re.compile(r"给我|告诉我|发我|发给我|显示|看看|看一下|查看|取回|拿回|找回|调出|是多少|是什么|多少|"
                       r"\breveal\b|\bshow\b|\btell me\b|\bgive me\b|\bwhat(?:'s| is)\b", re.I)
_ASK_NOUN = re.compile(r"token|key|密钥|秘钥|密码|口令|凭据|凭证|令牌|password|passwd|secret|#?\bv\d+\b", re.I)


def _asked_for_secret(message: str) -> bool:
    m = message or ""
    return bool(_ASK_VERB.search(m) and _ASK_NOUN.search(m))


def _clean(text: Optional[str]) -> str:
    """写入 / 发往外部服务之前：取回过的原文按字面隐去，其余按规则隐去。"""
    return _secret.clean(_vault.redact_revealed(text))


def _as_bool(v, default: bool) -> bool:
    if v is None or v == "":
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on", "y")


def _as_int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _said_on(objs: list) -> Dict[int, str]:
    """召回对象 → 说这句话的日期（按日志行号查中枢）。「上个月」「那天」这类问题离不开它。"""
    lines = {}
    for i, o in enumerate(objs):
        sid = getattr(o, "source_id", None)
        if sid is not None and str(sid).isdigit():
            lines[i] = int(sid)
    if not lines:
        return {}
    try:
        from nexsandglass.core import memid
        uniq = sorted(set(lines.values()))
        q = "SELECT line_start, ts FROM memories WHERE line_start IN (%s)" % ",".join("?" * len(uniq))
        ts = {r[0]: str(r[1])[:10] for r in memid.get_conn().execute(q, uniq)}
    except Exception:
        return {}
    return {i: ts[ln] for i, ln in lines.items() if ln in ts}


# Per-turn evidence is now indivisible: a full record fits or is omitted.
# Prefix slicing can remove a trailing negation/correction even below budget.
MEMORY_HEADER = "## Nyx memory (relevant to this turn; [date] = when it was said)"


def _memory_line(text, date) -> str:
    s = str(text or "")
    return f"- [{date}] {s}" if date else f"- {s}"


def _budget_memory_items(items, budget: int):
    """Fit complete evidence lines, including their dates and header overhead."""
    from nexsandglass.runtime.composition import ContextItem, ContextSection, compose_context
    items = list(items)
    section = ContextSection("memory", MEMORY_HEADER, prefix="", items=tuple(
        ContextItem(str(i), _memory_line(text, date)) for i, (text, date) in enumerate(items)))
    result = compose_context((section,), max(0, int(budget)))
    indices = [int(key) for _, key in result.selected]
    return [items[i] for i in indices], indices


def memory_block(items, *, token_budget: Optional[int] = None) -> str:
    """[(正文, 说这句话的日期)] → 注入给 agent 的那段文字（prefetch 与评测共用）。"""
    if token_budget is not None:
        items, _ = _budget_memory_items(items, token_budget)
        if not items:
            return ""
    lines = [MEMORY_HEADER]
    lines.extend(_memory_line(text, date) for text, date in items)
    return "\n".join(lines)


def _budget_blocks(blocks, budget: int) -> str:
    """Pack complete blocks without truncating instructions or provenance labels."""
    from nexsandglass.runtime.composition import ContextItem, ContextSection, compose_context
    section = ContextSection("blocks", prefix="", items=tuple(
        ContextItem(str(i), block) for i, block in enumerate(blocks) if block))
    return compose_context((section,), max(0, int(budget))).text


# nyx.json 的键 → 读设置时用的名字（同名环境变量设了的话优先）
_PROFILE_SETTINGS = (("locale", "NYX_LOCALE"), ("timezone", "NYX_TIMEZONE"),
                     ("response_language", "NYX_RESPONSE_LANGUAGE"),
                     ("semantic", "NYX_EMBED"), ("embedding_model", "NYX_EMBED_MODEL"),
                     ("embedding_api_url", "EMBEDDING_API_URL"),
                     ("embedding_user_agent", "EMBEDDING_USER_AGENT"), ("rerank", "NYX_RERANK"),
                     ("vault", "NYX_VAULT"), ("vault_reveal", "NYX_VAULT_REVEAL"), ("vault_kinds", "NYX_VAULT_KINDS"),
                     ("l3_llm", "NYX_L3_LLM"), ("lang", "NYX_LANG"), ("auto_purge", "NYX_AUTO_PURGE"),
                     ("follow_ups", "NYX_FOLLOW_UPS"), ("context_tokens", "NYX_CONTEXT_TOKENS"))


def _data_dir_in_use() -> Optional[str]:
    """这个进程已经定下的 nyx 数据目录（nexsandglass 已经 import 过才有）。"""
    import sys
    paths = sys.modules.get("nexsandglass.core.sandglass_paths")
    if paths is None:
        return None
    return os.environ.get("NEXSANDBASE_HOME") or getattr(paths, "_NB", None)


def _hermes_cfg():
    """nexsandglass_hermes 只用标准库；拿不到（旧式单文件部署）时退化为无配置。"""
    try:
        import nexsandglass_hermes as nh
        return nh
    except Exception:
        return None


class NexSandglassProvider(MemoryProvider):
    """Nyx 记忆提供器——纯本地零依赖，官方 MemoryProvider 契约。"""

    # 类级默认值：测试会用 __new__ 绕过 __init__ 直接调方法
    _config: dict = {}
    _lock = None
    _initialized = False
    voice_archive_protocol = voice_archive.PROTOCOL
    _voice_archive_active = False
    _voice_recall_open = False
    _voice_recall_epoch = None
    _voice_transitions = 0
    _voice_guard = threading.Lock()  # fallback for hosts constructing via __new__
    _turn_count = 0
    _use_facade = False
    _session_id = ""
    _hermes_home: Optional[str] = None
    _agent_context = "primary"
    _owner_ids: frozenset = frozenset()
    _bots_external = True
    _prefetch_budget = _PREFETCH_TOKENS_DEFAULT
    _turn_author: Optional[dict] = None
    _last_recall: Optional[int] = None
    _warm_thread = None
    _platform = ""
    _turn_no = 0
    _turn_message = ""
    _profile_env: Optional[dict] = None

    def __init__(self, config: dict = None):
        self._config = config or {}
        self._lock = threading.RLock()
        self._voice_guard = threading.Lock()
        self._store_context = None
        self._initialized = False
        self._turn_count = 0
        self._reset_context_state()

    def _clear_deliveries(self):
        self._context_traces = {}
        self._deliveries = context_delivery.DeliveryWindow()

    def _reset_context_state(self):
        self._clear_deliveries()
        self._system_reserved_tokens = 0
        self._voice_reserved_tokens = 0
        self._system_required_missing = False
        self._voice_required_missing = False
        self._last_view_references = ()
        self._model_check_scope = None
        self._voice_cursors = {}
        self._turn_focus = None
        self._working_turn_session = None

    # ═══════ MemoryProvider 核心接口 ═══════

    @property
    def name(self) -> str:
        # 与插件目录、memory.provider 同名（v7.17.0；以前是 nexsandglass —— Hermes 只拿它做日志和去重，
        # 入口点与 memory.provider: nexsandglass 这个旧名照样认）
        return "nyx"

    def _data_dir(self) -> str:
        bound = getattr(self, "_store_context", None)
        if bound is not None:
            return bound.data_dir
        nh = _hermes_cfg()
        if nh is not None:
            return nh.resolve_data_dir(self._hermes_home)
        return os.path.abspath(os.environ.get("NEXSANDBASE_HOME")
                               or os.path.expanduser("~/.neurobase"))

    def is_available(self) -> bool:
        """零 API Key：只看记忆目录能不能写（不碰网络）。"""
        if getattr(self, "_store_context", None) is None:
            self._bind_store_context()
        return not self.unavailable_reason()

    def _bind_store_context(self):
        from contextvars import copy_context
        from nexsandglass.core.store_context import StoreContext
        nh = _hermes_cfg()
        root = nh.resolve_data_dir(self._hermes_home) if nh else (
            os.environ.get("NEXSANDBASE_HOME") or os.path.expanduser("~/.neurobase"))
        try:
            from agent.secret_scope import get_secret
        except ImportError:
            values = {k: v for k, v in os.environ.items()
                      if k.endswith("_API_KEY") or k == "NYX_VAULT_KEY"}
            getter = lambda name: values.get(name, "")
        else:
            host_context = copy_context()
            getter = lambda name: host_context.copy().run(get_secret, name)
        previous = getattr(self, "_store_context", None)
        self._store_context = StoreContext(
            root, profile_id=str(self._hermes_home or "default"),
            settings=self._profile_env or {}, credential_getter=getter)
        if previous is not None and previous.data_dir != self._store_context.data_dir:
            self._initialized = False
            self._reset_context_state()

    @staticmethod
    def _legacy_layers_available():
        from nexsandglass.core.store_context import current
        from nexsandglass.core.sandglass_paths import _NB
        store = current()
        return store is None or store.data_dir == os.path.realpath(os.path.abspath(_NB))

    def unavailable_reason(self) -> str:
        d = self._data_dir()
        probe = d
        while probe and not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
        if probe and os.path.exists(probe) and not os.access(probe, os.W_OK):
            return _t(f"Nyx data directory is not writable: {d} (set NEXSANDBASE_HOME, or data_dir in nyx.json)",
                      f"Nyx 记忆目录不可写：{d}（设置 NEXSANDBASE_HOME 或 nyx.json 的 data_dir）")
        in_use = _data_dir_in_use()
        if (getattr(self, "_store_context", None) is None
                and in_use and os.path.abspath(in_use) != os.path.abspath(d)):
            # 一个进程只有一个 nyx 数据目录（模块在 import 时定下路径）。这个 profile 配的是另一个目录：
            # 不用，而不是悄悄写进别的 profile 的记忆里（v7.17.0）
            return _t(f"this Hermes process already serves the Nyx data directory {in_use} for another profile, and "
                      f"this profile's data_dir is {d}; Nyx keeps one data directory per process. Use the same "
                      "data_dir, or run this profile in its own process.",
                      f"这个 Hermes 进程已经在为另一个 profile 使用 Nyx 数据目录 {in_use}，而这个 profile 的 data_dir 是 {d}；"
                      "Nyx 一个进程只用一个数据目录。请用同一个 data_dir，或者让这个 profile 单独一个进程。")
        return ""

    def _read_config(self) -> dict:
        cfg = dict(self._config)
        nh = _hermes_cfg()
        if nh is not None:
            cfg = {**nh.load_config(self._hermes_home), **cfg}
        return cfg

    @staticmethod
    def _env_from(cfg: dict) -> dict:
        env = {e: str(cfg[k]) for k, e in _PROFILE_SETTINGS if cfg.get(k)}
        raw_headers = cfg.get("embedding_api_headers")
        if raw_headers:
            env["EMBEDDING_API_HEADERS"] = (
                json.dumps(raw_headers, ensure_ascii=False)
                if isinstance(raw_headers, dict)
                else str(raw_headers)
            )
        if cfg.get("context_tokens") is not None:
            env["NYX_CONTEXT_TOKENS"] = str(cfg["context_tokens"])
        if cfg.get("followup_cooldown_hours") is not None:
            env["NYX_FOLLOWUP_COOLDOWN_HOURS"] = str(cfg["followup_cooldown_hours"])
        env["NYX_VIA_HERMES"] = "1"
        return env

    def _load_settings(self) -> None:
        cfg = self._read_config()
        owners = cfg.get("owner_ids", os.environ.get("NYX_OWNER_IDS", ""))
        if isinstance(owners, str):
            owners = [o for o in re.split(r"[,，\s]+", owners) if o]
        self._owner_ids = frozenset(str(o) for o in (owners or []))
        self._bots_external = _as_bool(cfg.get("bots_are_external"), True)
        self._prefetch_budget = max(0, _as_int(cfg.get("prefetch_tokens"), _PREFETCH_TOKENS_DEFAULT))
        self._context_limit = cfg.get("context_tokens")
        # nyx.json 里的开关留在这个实例上，Hermes 每次调插件时绑到当前上下文（core/settings.py）。
        # v7.17.0 以前写进 os.environ：一个进程服务多个 profile 时，第一个 profile 的设置粘住所有 profile。
        # 读的时候仍然是环境变量 > nyx.json
        self._profile_env = self._env_from(cfg)
        with self._voice_guard:
            self._voice_cursors = {}
        self._turn_focus = None
        self._working_turn_session = None
        bound = getattr(self, "_store_context", None)
        if bound is not None:
            from dataclasses import replace
            self._store_context = replace(bound, settings=self._profile_env)

    def _settings_scope(self):
        """这个 profile 的设置。initialize 之前（Hermes 先问 is_available）按当前上下文的 profile 读 nyx.json，
        只算设置，不动 owner_ids 这些 —— 它们由 initialize 定。"""
        if self._profile_env is None:
            try:
                self._profile_env = self._env_from(self._read_config())
            except Exception as e:
                logger.warning("nyx: reading nyx.json failed (using defaults): %s", e)
                self._profile_env = {"NYX_VIA_HERMES": "1"}
        return _settings.scope(self._profile_env)

    def initialize(self, session_id: str = "", **kwargs) -> None:
        """设置沙漏路径、重建投石问路索引。

        kwargs（Hermes 注入）：hermes_home / platform / agent_context（非 primary 不写）/ ...
        """
        lock = self.__dict__.get("_lock") or threading.RLock()
        self._lock = lock
        with lock:
            if (self._session_id, self._hermes_home) != (session_id or "", kwargs.get("hermes_home") or self._hermes_home):
                self._reset_context_state()
            self._session_id = session_id or ""
            self._hermes_home = kwargs.get("hermes_home") or self._hermes_home
            self._agent_context = str(kwargs.get("agent_context") or "primary")
            self._platform = str(kwargs.get("platform") or "")
            self._load_settings()
            self._bind_store_context()
            nh = _hermes_cfg()
            home = nh.hermes_home(self._hermes_home) if nh else self._hermes_home
            self._delivery_home = os.path.realpath(home) if home else None
            from nexsandglass.core.store_context import scope
            with scope(self._store_context):
                self._initialize_once()

    def _initialize_once(self) -> None:
        if self._initialized:
            return
        nh = _hermes_cfg()
        if nh is not None and getattr(self, "_store_context", None) is None:
            nh.apply_data_dir(self._hermes_home)
        from nexsandglass.core.sandglass_paths import validate
        if getattr(self, "_store_context", None) is None:
            validate()
        else:
            for relative in ("", "scripts", "persona", "archive"):
                os.makedirs(os.path.join(self._store_context.data_dir, relative), exist_ok=True)
        if self._can_write():
            # v7.13.2：不再同步全量重建倒排（15 万条记忆时启动卡 2.8 秒）。
            # 索引本来就按日志行数增量补齐；放到后台补，并顺手把索引和日志镜像读进内存，
            # 第一轮对话不用再现场加载（实测首轮 1.4 秒 → 与之后各轮相同）
            self._warm_async()
            try:
                from nexsandglass.core import semantic
                semantic.warm_async()    # 后台：加载嵌入模型 + 回填历史向量（无后端时空操作）
            except Exception as e:
                logger.debug("语义索引回填未启动: %s", e)
            try:
                from nexsandglass.core import rerank
                rerank.warm_async()      # NYX_RERANK 开着时后台加载重排模型（没开时空操作）
            except Exception as e:
                logger.debug("重排模型预热未启动: %s", e)
        # Cognitive Memory OS feature flag：NYX_USE_FACADE=1 时走稳定门面（默认关）
        self._use_facade = os.environ.get("NYX_USE_FACADE", "0") == "1"
        self._initialized = True
        logger.info("NexSandglass MemoryProvider initialized (context=%s, owners=%d, facade=%s)",
                    self._agent_context, len(self._owner_ids), self._use_facade)

    def _can_write(self) -> bool:
        return (self._agent_context or "") in _WRITE_CONTEXTS

    def _context_tokens(self) -> int:
        default = max(0, self._bundle_max_tokens()) + self._prefetch_budget
        value = _settings.get("NYX_CONTEXT_TOKENS")
        if value in (None, ""):
            value = getattr(self, "_context_limit", None)
        return max(0, _as_int(default if value is None else value, default))

    def _context_request(self, channel, budget, *, query="", session_id="", deadline=None):
        from hashlib import sha256
        from nexsandglass.runtime.contracts import RecallRequest, LanguageContext
        sid = str(session_id or self._session_id or "") or None
        if sid and (not sid.strip() or len(sid) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in sid)):
            sid = "sha256:" + sha256(sid.encode()).hexdigest()
        preferred = _settings.get("NYX_RESPONSE_LANGUAGE").strip()
        language = LanguageContext(response_language=preferred, response_basis="configuration") if preferred else None
        return RecallRequest(query=_clean(query), token_budget=max(0, int(budget)),
                             session_id=sid, turn_id=str(getattr(self, "_turn_no", 0)),
                             channel=channel, deadline=deadline, language=language)

    @staticmethod
    def _render_context(request, sections, **kwargs):
        from nexsandglass.runtime.host_context import render_host_context
        from nexsandglass.runtime.presentation import presentation_for
        return render_host_context(request, sections, presentation=presentation_for(request.language), **kwargs)

    def _remember_context(self, packet, trace):
        traces = dict(getattr(self, "_context_traces", {}))
        traces[packet.channel] = trace
        self._context_traces = traces
        if not hasattr(self, "_deliveries"):
            self._deliveries = context_delivery.DeliveryWindow()
        return self._deliveries.remember(packet, trace)

    def context_trace(self, channel: str = "", *, request_id: str = "") -> dict:
        """Latest diagnostics or one retained request. Unobserved stages are unknown."""
        if self.unavailable_reason() or not hasattr(self, "_deliveries"):
            return {}
        if request_id:
            item = self._deliveries.lookup(channel, request_id)
            return item.export() if item else {}
        traces = self._context_traces
        if channel:
            return self._deliveries.describe(traces[channel]) if channel in traces else {}
        return {name: self._deliveries.describe(trace) for name, trace in traces.items()}

    def delivery_report(self, channel: str = "") -> dict:
        """Counts only, over at most 128 recent final contexts with evidence."""
        if self.unavailable_reason() or not hasattr(self, "_deliveries"):
            return {}
        return self._deliveries.report(channel)

    def confirm_context(self, channel: str, request_id: str, *, text_sha256: str,
                        stage: str, used_evidence_ids=None) -> bool:
        """In-process trusted host confirmation. Never accept these from a model tool."""
        if (not all(type(v) is str for v in (channel, request_id, text_sha256, stage))
                or not self._voice_recall_open or self.unavailable_reason()):
            return False
        item = self._deliveries.lookup(channel, request_id)
        if (not item or text_sha256 != item.trace.text_sha256
                or time.monotonic() - item.created >= context_delivery.MAX_AGE):
            return False
        trace = item.trace
        if channel == "conduit_voice_recall" and trace.revision:
            with self._voice_guard:
                call = trace.session_id.removeprefix("conduit-voice:")
                cursor = self._voice_cursors.get(call)
                if (self._voice_transitions or not cursor or cursor.request_id != request_id
                        or cursor.expires <= time.monotonic()):
                    return False
                return item.advance(stage, used_evidence_ids)
        if self._context_traces.get(channel) is not trace:
            return False
        if channel == "hermes_prefetch" and trace.turn_id != str(self._turn_no):
            return False
        if not item.advance(stage, used_evidence_ids):
            return False
        if stage == "applied" and item.followups and self._can_write():
            try:
                from nexsandglass.core import followups
                if not _recording.paused():
                    followups.record_applied(item.followups)
            except Exception:
                logger.warning("Nyx follow-up cooldown unavailable")
        return True

    def register_delivery_hooks(self, ctx):
        from nexsandglass_hermes.delivery import register
        register(ctx, self)

    def _personal_context(self, *, voice=False, deadline=None):
        from nexsandglass.runtime.host_context import personal_sections
        sections, errors = [], []
        for source in ("profile", "followups"):
            try:
                sections.extend(personal_sections(voice=voice, deadline=deadline, source=source))
            except TimeoutError:
                if voice:
                    raise
                errors.append(source + "_unavailable")
            except Exception:
                logger.warning("Nyx host context source is unavailable: %s", source)
                errors.append(source + "_unavailable")
        return tuple(sections), tuple(errors)

    @staticmethod
    def _warm(auto_purge: bool = False) -> None:
        """增量补齐索引 + 把倒排与日志镜像读进内存 + 一次预热召回（连接、Déjà Vu、时序表）；
        auto_purge：顺手清理隔离区里过了保留期的（一天最多一次，core/autopurge.py）。"""
        t0 = time.time()
        try:
            from nexsandglass.core import sandglass_sqlite, journal_mirror
            from nexsandglass.features import sandglass_vault
            sandglass_sqlite.sync_incremental()
            sandglass_vault._sync_index()
            journal_mirror.records(sandglass_vault._journal_path())
            from nexsandglass.runtime.orchestrator import get_orchestrator
            get_orchestrator().recall("记忆预热", token_budget=200)
            logger.info("Nyx 预热完成：%.0f ms", (time.time() - t0) * 1000)
            # 常驻画像：老库升级后第一次要把历史上用户说过的话分一遍类，放在后台做（v7.19.0）
            from nexsandglass.core import profile
            n = profile.refresh()
            if n:
                logger.info("Nyx 画像：新收进 %d 条", n)
            from nexsandglass.core import followups
            n = followups.refresh()
            if n:
                logger.info("Nyx 待跟进：新收进 %d 件", n)
        except Exception as e:
            logger.warning("Nyx 预热失败（不影响使用，首轮查询会现场加载）: %s", e)
        if auto_purge:
            try:
                from nexsandglass.core import autopurge
                autopurge.run_if_due()
            except Exception as e:
                logger.warning("Nyx: automatic purge of the quarantine failed (doctor shows it): %s", e)

    def _warm_async(self) -> None:
        # 这个 profile 的设置在这里读：后台线程不一定带得上当前的设置作用域
        try:
            from nexsandglass.core import autopurge
            auto = autopurge.enabled()
        except Exception:
            auto = False
        target = (lambda: self._warm(auto_purge=True)) if auto else self._warm    # noqa: E731
        try:
            from agent.memory_provider import spawn_context_thread
            t = spawn_context_thread(target, name="nyx-warm")
        except Exception:
            from nexsandglass.core.store_context import spawn_thread
            t = spawn_thread(target, name="nyx-warm", daemon=True)
        t.start()
        self._warm_thread = t

    def pulse_interests(self, *, hermes_home: str, topics: tuple[str, ...]) -> tuple[dict, ...]:
        """Optional host capability. Safe to call before initialize, never a tool."""
        from nexsandglass.core.pulse_interests import read
        return read(self, hermes_home=hermes_home, topics=topics)

    def voice_prompt_block(self, *, max_chars: int = _VOICE_CONTEXT_MAX_CHARS,
                           ready_timeout: float = _VOICE_READY_TIMEOUT_S) -> str:
        """Dedicated trusted startup facts under shared token and voice char caps."""
        limit = min(_VOICE_CONTEXT_MAX_CHARS, max(0, int(max_chars)))
        budget = min(max(0, self._bundle_max_tokens()), self._context_tokens())
        deadline = time.monotonic() + min(_VOICE_READY_TIMEOUT_S, max(0.0, float(ready_timeout)))
        request = self._context_request("conduit_voice", budget, deadline=deadline)
        sections, errors = (), ()
        if limit and budget and not self.unavailable_reason():
            try:
                sections, errors = self._personal_context(voice=True, deadline=deadline)
            except TimeoutError:
                packet, trace = self._render_context(request, (), reason_codes=("context_pending",))
                self._remember_context(packet, trace)
                raise
        packet, trace = self._render_context(request, sections, max_chars=limit, reason_codes=errors)
        self._remember_context(packet, trace)
        self._voice_reserved_tokens = max(getattr(self, "_voice_reserved_tokens", 0), packet.est_tokens)
        self._voice_required_missing = "required_context_unavailable" in packet.reason_codes
        return packet.text

    def _scoped_system_prompt_block(self) -> str:
        """Canonical profile views only; legacy L3 globals are not store-aware."""
        from nexsandglass.core import memid
        from nexsandglass.runtime.composition import ContextItem, ContextSection
        budget = min(max(0, self._bundle_max_tokens()), self._context_tokens())
        request = self._context_request("hermes_system", budget)
        errors = ("legacy_layers_unavailable",)
        try:
            if self.unavailable_reason():
                sections, errors = (), ("provider_unavailable",)
            else:
                personal, source_errors = self._personal_context() if budget else ((), ())
                sections = list(personal)
                errors += source_errors
                tail = (f"Nyx memory: {memid.count()} entries. When the user refers to something from the past "
                        "that is not shown here, search it with nyx_search.")
                vault_on = _vault.level() == "on"
                if vault_on and _vault.model_policy() is not None:
                    tail += "\nVault entries can only be checked privately following the user's exact verification request."
                elif vault_on:
                    tail += ("\n`#vN` in a memory is a secret-vault entry id. Call nyx_secret_reveal only when "
                             "the user explicitly asks to see the secret; never guess, reconstruct or repeat it.")
                sections.append(ContextSection("host.status", prefix="", priority=10,
                                               items=(ContextItem("status", tail, required=vault_on),)))
            packet, trace = self._render_context(request, sections, reason_codes=errors)
        except Exception:
            logger.warning("Nyx scoped system context generation failed")
            self._system_required_missing = True
            packet, trace = self._render_context(request, (), reason_codes=("context_unavailable",))
            self._remember_context(packet, trace)
            return ""
        self._remember_context(packet, trace)
        self._system_reserved_tokens = max(getattr(self, "_system_reserved_tokens", 0), packet.est_tokens)
        self._system_required_missing = "required_context_unavailable" in packet.reason_codes
        return packet.text

    def system_prompt_block(self) -> str:
        """每个会话常驻的那一段（v7.19.0 重写）。

        只放对 agent 有用、而且来自这个用户自己的内容，有内容的才出现：
          [About the user]          画像：用户亲口说过的长期信息（core/profile.py）——
                                    对 agent 的要求、饮食和健康禁忌、家人和宠物、住处和工作、喜好
          [Who you are]             persona.md（用户用 persona_build 生成过才有）
          [Where you are heading]   决策偏移、最近的决定、图谱里的矛盾、情绪 —— 平稳时不写
          [How you got here]        织线因果（三元组够多时）
          [Unfinished]              待办和纪律
        以前还有 [Core facts]（一次空问题召回 = 日志里最早的十来条，混着助手的客套话）、
        [Contradictions]（含「不要 / 别」就算矛盾）、[Confidence] / [Time]、写死的场景和阶段 —— v7.19.0 去掉。
        """
        if not self._legacy_layers_available():
            return self._scoped_system_prompt_block()
        try:
            from nexsandglass.features.sandglass_think import comprehensive_offset, _current_stage
            from nexsandglass.features.sandglass_think import _emotional_entropy, search_filter

            # 中枢里没删的条数（v7.20.0）：以前数日志行，隔离区里的、/nyx forget-last 送走的也算进去
            try:
                from nexsandglass.core import memid
                total = memid.count()
            except Exception:
                from nexsandglass.features.sandglass_vault import count
                total = count()
            # 阶段只在真的有阶段时间线时才写：没有时间线时 _current_stage 回一个写死的默认值（"2026-06"）
            from nexsandglass.features import sandglass_think as _st
            stage = _current_stage() if os.path.exists(getattr(_st, "_PERSONA_TIMELINE", "") or "") else ""
            from nexsandglass.runtime.composition import ContextItem, ContextSection
            budget = min(max(0, self._bundle_max_tokens()), self._context_tokens())
            request = self._context_request("hermes_system", budget)
            if self.unavailable_reason():
                packet, trace = self._render_context(request, (), reason_codes=("provider_unavailable",))
                self._remember_context(packet, trace)
                return ""
            sections, source_errors = self._personal_context() if budget else ((), ())
            sections = list(sections)
            blocks = []

            # ═══════ 你是谁（persona.md） ═══════
            try:
                sf = search_filter("")
                if sf.get("persona_context"):
                    raw = sf["persona_context"]
                    if raw.strip():
                        blocks.append("[Who you are]\n" + raw.strip())
            except Exception:
                logger.debug("search_filter 失败", exc_info=True)

            # ═══════ 你在往哪走：只写有内容的 ═══════
            off = comprehensive_offset()
            mood = _mood(_emotional_entropy())
            off_label = _OFFSET_LABELS.get(off.get('direction', ''), 'steady')
            off_pct = off.get('offset', 0)
            layer2 = ["[Where you are heading]"]
            if off_label != "steady":
                layer2.append(f"💰 leaning {off_label} ({off_pct:+d}%)")

            # 最近决策
            decisions = []
            try:
                from nexsandglass.core.sandglass_paths import _NB
                dlog = os.path.join(_NB, "persona", "decision-log.jsonl")
                if os.path.exists(dlog):
                    with open(dlog, "r", encoding="utf-8") as f:
                        all_lines = f.readlines()
                    recent = [json.loads(l) for l in all_lines[-10:]]
                    recent = [d for d in recent if d.get("decision")]
                    seen_d, unique_d = set(), []
                    for d in reversed(recent):
                        if d["decision"] not in seen_d:
                            seen_d.add(d["decision"])
                            unique_d.append(d)
                        if len(unique_d) >= 2:
                            break
                    unique_d.reverse()
                    decisions = [d['decision'] for d in unique_d]
                    # 子串去重：短的被长的包含→去掉短的
                    if len(decisions) == 2 and decisions[0] in decisions[1]:
                        decisions = [decisions[1]]
                    elif len(decisions) == 2 and decisions[1] in decisions[0]:
                        decisions = [decisions[0]]
            except Exception:
                pass
            if decisions:
                layer2.append(f"📋 Recent: {'; '.join(decisions)}")

            # 矛盾检测
            try:
                from nexsandglass.l3.weave_l3 import weave_contradiction
                contra = weave_contradiction()
                if contra.get("conflicts"):
                    c0 = contra["conflicts"][0]
                    if c0.get("conflict"):
                        layer2.append(f"⚠️ {c0['conflict']}")
            except Exception:
                logger.debug("矛盾检测失败", exc_info=True)

            if mood != "steady":
                layer2.append(f"🎭 Mood: {mood}")
            if len(layer2) > 1:
                blocks.append("\n".join(layer2))

            # ═══════ 你怎么变成这样 ═══════
            thread_layer = ""
            try:
                from nexsandglass.features.weavethread import wthread_stats, wthread_weave
                stats = wthread_stats()
                if stats["total_triples"] >= 20:
                    thread = wthread_weave(limit=3)
                    if thread and thread != "织线因果:":
                        thread_layer = thread
            except Exception:
                logger.debug("织线失败", exc_info=True)

            # ═══════ 还没做完 ═══════
            layer4 = []

            # 待办
            tasks = []
            try:
                from nexsandglass.l3.l3_tasks import task_pending
                tp = task_pending()
                if tp:
                    tasks = [t['task'] for t in tp[:3]]
            except Exception:
                pass

            # 纪律
            rules = []
            try:
                from nexsandglass.utils.discipline import iron_rules_with_counts
                raw_rules = iron_rules_with_counts(3)
                if raw_rules:
                    if any(c > 0 for _, c in raw_rules):
                        rules = [f"{r} ×{c}" for r, c in raw_rules]
                    else:
                        rules = [r for r, _ in raw_rules]
            except Exception:
                pass

            if tasks or rules:
                header = "[Unfinished]"
                if tasks:
                    layer4.append(header)
                    layer4.append("To do:")
                    layer4.extend(f"  {i+1}. {t}" for i, t in enumerate(tasks))
                if rules:
                    if not tasks:
                        layer4.append(header)
                    layer4.append("Rules:")
                    layer4.extend(f"  {i+1}. {r}" for i, r in enumerate(rules))
                open_loops_layer = "\n".join(layer4[1:]) if len(layer4) > 1 else ""
            else:
                open_loops_layer = ""

            if thread_layer:
                blocks.append("[How you got here]\n" + thread_layer)
            if open_loops_layer:
                blocks.append("[Unfinished]\n" + open_loops_layer)

            tail = (f"Nyx memory: {total} entries. When the user refers to something from the past that is not "
                    f"shown here, search it with nyx_search.")
            if stage:
                tail += f" Stage: {stage}."
            warn = self._health_warning()
            if _vault.level() == "on" and _vault.model_policy() is not None:
                tail += "\nVault entries can only be checked privately following the user's exact verification request."
            elif _vault.level() == "on":
                tail += ("\n`#vN` in a memory is a secret-vault entry id. Call nyx_secret_reveal only when the user "
                         "explicitly asks to see the secret; never guess, reconstruct or repeat it.")
            for i, block in enumerate(blocks):
                sections.append(ContextSection("host." + str(i), prefix="", priority=20,
                                               items=(ContextItem("value", _clean(block)),)))
            sections.append(ContextSection("host.status", prefix="", priority=10,
                                           items=(ContextItem("status", _clean(tail),
                                                              required=_vault.level() == "on"),)))
            if warn:
                sections.append(ContextSection("host.health", prefix="", priority=80,
                                               items=(ContextItem("warning", _clean(warn)),)))
            packet, trace = self._render_context(request, sections, reason_codes=source_errors)
            self._remember_context(packet, trace)
            self._system_reserved_tokens = max(getattr(self, "_system_reserved_tokens", 0), packet.est_tokens)
            self._system_required_missing = "required_context_unavailable" in packet.reason_codes
            return packet.text
        except Exception:
            logger.warning("Nyx system context generation failed")
            self._system_required_missing = True
            if "request" in locals():
                packet, trace = self._render_context(request, (), reason_codes=("context_unavailable",))
                self._remember_context(packet, trace)
            return ""

    @staticmethod
    def _health_warning() -> str:
        """语义索引自检失败时给 agent 的一行提醒（v7.13.3）。

        这一路曾经静默失效一个月：失败只进日志，没有人看日志。提醒放在系统提示里，
        agent 会看到并转告主人；全量自检较慢（要扫整份日志），这里只查最容易静默坏掉的那一项。
        """
        try:
            from nexsandglass.core import semantic
            hc = semantic.health_check()
        except Exception as e:
            return f"⚠️ Nyx health: could not read the semantic index status ({e}). Ask the user to run `{_hints.cmd('doctor')}`."
        if hc.get("ok"):
            return ""
        why = "; ".join(hc.get("problems") or [])[:200]
        return (f"⚠️ Nyx health: semantic search is unavailable ({why}). Lexical recall still works. "
                f"Ask the user to run `{_hints.cmd('doctor')}`, or call nyx_health for details.")

    def _signal_line(self) -> str:
        """偏移 + 情绪：主注入已有全貌，这里只给最动态的信号。"""
        if not self._legacy_layers_available():
            return ""
        try:
            from nexsandglass.features.sandglass_think import comprehensive_offset, _emotional_entropy
            off = comprehensive_offset()
            ent = _emotional_entropy()
            mood = _mood(ent)
            off_d = _OFFSET_LABELS.get(off.get('direction', ''), 'steady')
            if off_d == "steady" and mood == "steady":
                # 平稳时这一行不带任何信息，Hermes 却会把它留在每条用户消息里、之后每轮重发（v7.19.0 起不写）
                return ""
            return f"## Now\nDecision drift: {off_d} ({off.get('offset', 0):+d}%) | Mood: {mood}\n"
        except Exception:
            return ""

    def _working_turn_owner(self, query, session_id):
        """Only a host-attributed, current primary Hermes turn can carry a focus."""
        if (not session_id or session_id != getattr(self, "_working_turn_session", None)
                or session_id != self._session_id or self._platform == "conduit_voice"
                or session_id == "conduit-voice" or self._agent_context != "primary"
                or self._turn_no < 1 or _clean(self._turn_message) != _clean(query)
                or getattr(self, "_store_context", None) is None):
            return None
        author = self._turn_author or {}
        if author.get("is_bot") or self._user_source() != "user":
            return None
        if (self._owner_ids or author) and not author.get("id"):
            return None
        return (str(author.get("id") or ""), str(author.get("name") or ""))

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Render this turn against the shared quota left by returned snapshots."""
        from nexsandglass.runtime.composition import ContextItem, ContextSection
        from nexsandglass.language.query import is_focus_question
        self._last_recall = None
        previous = getattr(self, "_turn_focus", None)
        self._turn_focus = None
        owner = self._working_turn_owner(query, session_id)
        self._working_turn_session = None
        followup = is_focus_question(query or "")
        carried = None
        reserved = max(getattr(self, "_system_reserved_tokens", 0),
                       getattr(self, "_voice_reserved_tokens", 0))
        budget = min(self._prefetch_budget, max(0, self._context_tokens() - reserved))
        request = self._context_request("hermes_prefetch", budget, query=query, session_id=session_id)
        sections, errors = [], []
        blocked = (getattr(self, "_system_required_missing", False)
                   or getattr(self, "_voice_required_missing", False))
        if not self.unavailable_reason() and not blocked and budget:
            if not is_trivial_prompt(query):
                warm = getattr(self, "_warm_thread", None)
                if warm is not None and warm.is_alive():
                    warm.join(_as_int(os.environ.get("NYX_WARM_WAIT_SECONDS"), 10))
                try:
                    if previous and followup and owner is not None:
                        work, task, turn, speaker = previous
                        if turn + 1 == self._turn_no and speaker == owner:
                            carried = work.focus_record(task.version)
                    if carried:
                        text, date, ref = carried
                        items, refs, withheld = [(text, date)], (ref,), 0
                    else:
                        items, objs, withheld = self._recall_view(
                            _clean(query), session_id=session_id, token_budget=budget)
                        refs = getattr(self, "_last_view_references", ())
                    entries = tuple(ContextItem(str(i), _memory_line(text, date),
                                                evidence=(refs[i],) if i < len(refs) else ())
                                    for i, (text, date) in enumerate(items))
                    sections.append(ContextSection("retrieval", MEMORY_HEADER, entries, priority=50, prefix=""))
                    if withheld:
                        errors.append("unsafe_sources_withheld")
                except Exception:
                    logger.warning("Nyx host recall is unavailable")
                    errors.append("recall_unavailable")
            notices = []
            sig = self._signal_line()
            if sig:
                notices.append(sig)
            paused = _recording.paused()
            if paused:
                notices.append("(Nyx recording paused by the user; /nyx resume enables recording.)")
            if notices:
                sections.append(ContextSection("notices", prefix="", priority=60,
                                               items=tuple(ContextItem(str(i), text) for i, text in enumerate(notices))))
        else:
            if blocked:
                errors.append("required_context_unavailable")
            elif self.unavailable_reason():
                errors.append("provider_unavailable")
        packet, trace = self._render_context(
            request, sections, reserved_tokens=reserved, reason_codes=errors,
            max_chars=4000 if self._platform == "conduit_voice" else None)
        if carried and work.focus_record(task.version) != carried:
            packet, trace = self._render_context(
                request, [section for section in sections if section.key != "retrieval"],
                reserved_tokens=reserved, reason_codes=(*errors, "working_focus_changed"))
        if owner is not None and not followup and len(packet.evidence) == 1:
            ref = packet.evidence[0]
            if (ref.source_mem_id and ref.trust_signal == "trusted"
                    and ref.retrieval_source in ("search_router", "shadow", "sandglass")):
                from nexsandglass.runtime import WorkingMemory
                work = WorkingMemory(self._store_context, request.session_id)
                task = work.activate("hermes-turn", focus_id=ref.source_mem_id)
                self._turn_focus = (work, task, self._turn_no, owner)
        self._remember_context(packet, trace)
        if packet.evidence:
            self._last_recall = len(packet.evidence)
        return packet.text

    def _recall_view(self, query: str, *, session_id: str = "", token_budget: Optional[int] = None):
        """Legacy tuple view backed by the common typed candidate and render path."""
        from nexsandglass.runtime import intent as _intent
        from nexsandglass.runtime.host_context import recall_host_context
        budget = self._prefetch_budget if token_budget is None else max(0, int(token_budget))
        request = self._context_request("hermes_retrieval", budget, query=query, session_id=session_id)
        cap = max(12, self._prefetch_budget // 100, _intent.breadth_lines(request.query))
        packet, trace, mc = recall_host_context(request, limit=cap, heading=MEMORY_HEADER,
                                               include_dates=True, filter_relevance=True)
        self._remember_context(packet, trace)
        selected = {ref.memory_id for ref in packet.evidence}
        objs = [obj for obj in mc.objects if obj.memory_id in selected] if mc else []
        dates = _said_on(objs)
        items = [(obj.content, dates.get(i)) for i, obj in enumerate(objs)]
        self._last_view_references = packet.evidence
        return items, objs, len(mc.withheld or []) if mc else 0

    def _admit_voice(self, read, session_id, voice_turn):
        # A newer transcript must retire earlier work even when its own
        # wait for the profile lock times out. Keep one slot per call.
        turn = None
        if voice_turn is not None:
            turn = _VoiceTurn(**voice_turn)
            turn.validate(session_id)
        with self._voice_guard:
            if not read.current(self) or self._voice_transitions:
                return None
            prior = None
            if turn is not None:
                now = time.monotonic()
                prior = self._voice_cursors.get(turn.call_id)
                if prior and prior.expires <= now:
                    prior = None
                if prior and turn.revision <= prior.turn.revision:
                    return None
                self._voice_cursors.pop(turn.call_id, None)
                if len(self._voice_cursors) >= 32:
                    self._voice_cursors.pop(next(iter(self._voice_cursors)))
                self._voice_cursors[turn.call_id] = _VoiceCursor(turn, None, now + 120)
            return read._replace(turn=turn, prior=prior)

    def voice_recall_block(self, query: str, *, session_id: str = "", max_utf8_bytes: int = 500,
                           timeout_seconds: float = 0.75, voice_turn: dict | None = None) -> str:
        """Optional read-only voice capability; original prefetch stays compatible.

        The UTF-8 cap includes headings/framing, and canonical evidence items
        remain indivisible. No warm-thread join occurs. The deadline bounds
        planner waits and drops late output; hosts must also bound their wait
        on this synchronous call because arbitrary I/O cannot be cancelled.
        """
        from nexsandglass.runtime.host_context import recall_host_context
        from nexsandglass.runtime.presentation import presentation_for
        cap, _ = _voice_recall_limits(max_utf8_bytes, timeout_seconds)
        read = _VOICE_READ.get()
        if read is None:
            return ""
        deadline, turn, prior = read.deadline, read.turn, read.prior
        reserved = max(getattr(self, "_system_reserved_tokens", 0),
                       getattr(self, "_voice_reserved_tokens", 0))
        budget = min(self._prefetch_budget, max(0, self._context_tokens() - reserved))
        request = self._context_request("conduit_voice_recall", budget, query=query,
                                        session_id=session_id, deadline=deadline)
        from nexsandglass.language.query import is_focus_question
        followup = turn is not None and is_focus_question(query)
        if turn is not None:
            request = replace(request, turn_id=turn.turn_id, revision=turn.revision)
            if prior and prior.expires <= time.monotonic():
                prior = None
        reason = None
        if not self._voice_recall_open:
            reason = "provider_closed"
        elif self.unavailable_reason():
            reason = "provider_unavailable"
        elif (getattr(self, "_system_required_missing", False)
              or getattr(self, "_voice_required_missing", False)):
            reason = "required_context_unavailable"
        elif followup and (prior is None or prior.focus_id is None or prior.turn.turn_id == turn.turn_id
                           or turn.previous_revision != prior.turn.revision):
            reason = "voice_focus_unavailable"
        if reason or not cap or not budget or is_trivial_prompt(query) or time.monotonic() >= deadline:
            packet, trace = self._render_context(request, (), reserved_tokens=reserved,
                                                max_utf8_bytes=cap, reason_codes=(reason,) if reason else ())
        else:
            try:
                if followup:
                    packet, trace = self._render_voice_focus(request, prior.focus_id, reserved, cap)
                else:
                    packet, trace, _ = recall_host_context(
                        request, limit=max(12, budget // 100), heading=MEMORY_HEADER, include_dates=True,
                        filter_relevance=True, presentation=presentation_for(request.language),
                        max_utf8_bytes=cap, _canonical_only=True)
                    trace = replace(trace, reserved_tokens=reserved)
            except Exception:
                logger.warning("Nyx voice recall is unavailable")
                packet, trace = self._render_context(request, (), reserved_tokens=reserved,
                    max_utf8_bytes=cap, reason_codes=("recall_unavailable",))
        if time.monotonic() >= deadline:
            packet, trace = self._render_context(request, (), reserved_tokens=reserved,
                max_utf8_bytes=cap, deadline_exceeded=True)
        with self._voice_guard:
            if not read.current(self) or (packet.text and time.monotonic() >= deadline):
                return ""
            if turn is not None:
                # A budget cut can leave one source while hiding a correction.
                # Optional source errors can mark a complete rendering partial.
                focus = None
                if (not followup and not trace.omitted_count
                        and len(packet.evidence) == 1 and packet.evidence[0].trust_signal == "trusted"):
                    focus = packet.evidence[0].source_mem_id
                if (prior and prior.request_id and prior.turn.turn_id != turn.turn_id
                        and prior.turn.revision == turn.previous_revision and prior.expires > time.monotonic()):
                    # Client reports queue acceptance for the earlier revision.
                    # Neither transport nor provider application is attested.
                    earlier = self._deliveries.lookup(packet.channel, prior.request_id)
                    if earlier:
                        earlier.advance("queued")
            request_id = self._remember_context(packet, trace)
            if turn is not None:
                self._voice_cursors[turn.call_id] = _VoiceCursor(turn, focus, time.monotonic() + 120, request_id)
            return packet.text

    def _render_voice_focus(self, request, focus_id, reserved, cap):
        from nexsandglass.runtime import WorkingMemory, ContextItem, ContextSection
        work = WorkingMemory(self._store_context, request.session_id)
        task = work.activate("voice-followup", focus_id=focus_id)
        record = work.focus_record(task.version)
        if record:
            text, date, ref = record
            item = ContextItem(focus_id, _memory_line(text, date), evidence=(ref,))
            section = ContextSection("retrieval", MEMORY_HEADER, (item,), prefix="")
            result = self._render_context(request, (section,), reserved_tokens=reserved, max_utf8_bytes=cap)
            if work.focus_record(task.version) == record:
                return result
        return self._render_context(request, (), reserved_tokens=reserved, max_utf8_bytes=cap,
                                    reason_codes=("voice_focus_unavailable",))

    def queue_prefetch(self, query: str, *, session_id: str = "") -> None:
        """不预取：召回在 prefetch 里对本轮问题现做（见 prefetch 文档）。"""
        return None

    def recall_status(self):
        if self._last_recall:
            return RecallStatus(provider_label="Nyx", count=int(self._last_recall))
        return None

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        """记下这一轮是谁写的（多人会话里 sync_turn 可能拿不到 turn_author）；核对保险箱的确认短语。"""
        if int(turn_number or 0) != self._turn_no + 1:
            self._turn_focus = None
        self._working_turn_session = self._session_id
        if hasattr(self, "_deliveries"):
            self._deliveries.attempt = None
            self._context_traces.pop("hermes_prefetch", None)
        self._turn_no = int(turn_number or 0)
        self._turn_message = message if isinstance(message, str) else ""
        scope = (self._session_id, self._turn_no)
        if getattr(self, "_model_check_scope", None) != scope:
            self._model_check_scope = scope
            self._model_check_used = False
            self._model_check_deadline = time.monotonic() + _PRIVATE_VAULT_APPROVAL_SECONDS
        if _vault.level() == "on":
            _vault.check_confirm(self._session_id, self._turn_message, self._turn_no)
        aid, aname = kwargs.get("author_id"), kwargs.get("author_name")
        if aid is None and aname is None and not kwargs.get("author_is_bot"):
            self._turn_author = None
        else:
            self._turn_author = {"id": aid, "name": aname, "is_bot": bool(kwargs.get("author_is_bot"))}

    def _user_source(self, turn_author: Optional[dict] = None) -> str:
        """用户一侧这句话算谁说的：主人 → user（principal）；机器人 / 非主人 → 外部来源。

        不配置 owner_ids = 单人会话，全部按主人记（与 v7.11 行为一致）。
        """
        a = turn_author if turn_author is not None else self._turn_author
        if not a:
            return "user"
        if a.get("is_bot") and self._bots_external:
            return "bot"
        if self._owner_ids:
            ident = {str(a.get("id") or ""), str(a.get("name") or "")} - {""}
            if not (ident & self._owner_ids):
                return "participant"
        return "user"

    def sync_turn(self, user_content: str, assistant_content: str, *, session_id: str = "",
                  messages: Optional[List[Dict[str, Any]]] = None,
                  turn_author: Optional[Dict[str, Any]] = None, **kwargs) -> None:
        """每轮对话后：raw 落沙（审计日志）+ 候选晋升（只写值得长期记住的）。

        同步执行是有意的：MemoryManager.sync_all 已经把它放在**串行**后台线程上，
        第 N 轮一定先于第 N+1 轮落盘，flush_pending 也等得到它；自己再起线程会破坏这两条。

          - 每条消息先落沙 sandglass（保留作审计日志），发送者按 turn_author 绑定来源
          - 用 PromotionEngine 判断是否晋升长期（Promote/SessionOnly/Drop）
          - 只对 promote 的候选经 orchestrator 写长期 engram/fact
        """
        if self._voice_archive_active and not self._voice_recall_open:
            return
        if not self._can_write() or _recording.paused():
            return                              # 暂停记录（/nyx pause，v7.20.0）：这一轮不写
        sid = session_id or self._session_id or ""
        written: List[str] = []
        claims = None
        # Only an explicitly opted-in archive writer may provide identities.
        # Ordinary chat message metadata never selects the voice write path.
        if self._voice_archive_active or kwargs.get("voice_archive_protocol") == self.voice_archive_protocol:
            try:
                sides = voice_archive.parse(messages)
                if (bool(sides["user"]) != bool(user_content) or
                        bool(sides["assistant"]) != bool(assistant_content)):
                    raise ValueError("voice archive side mismatch")
                claims = voice_archive.reserve(sides)
            except Exception:
                logger.warning("Nyx voice archive requires review")
                return
            if not claims:
                return
            if "user" not in claims:
                user_content = ""
            if "assistant" not in claims:
                assistant_content = ""
        # 密钥 / 密码在进入任何存储之前隐去：日志、中枢、engram、影子沙、图谱、向量都只见到占位符（v7.14.0）
        try:
            user_content, assistant_content = self._scrub_turn(user_content, assistant_content)
        except Exception:
            if claims is None:
                raise
            logger.warning("Nyx voice archive sanitization failed, review receipts")
            return
        user_src = self._user_source(turn_author)
        pairs = [(user_content, user_src, user_src, "user"), (assistant_content, "agent", "assistant", "assistant")]
        _turn_begin(sid)                        # 与下面的 finally 成对：/nyx forget-last 等这一轮写完
        try:
            from nexsandglass.runtime.orchestrator import get_orchestrator
            from nexsandglass.runtime.promotion import PromotionEngine
            orch = get_orchestrator()
            eng = PromotionEngine(use_llm=False, timeout=2.0)

            for msg, sender, source, role in pairs:
                if not msg:
                    continue
                mid = ""
                # 1. raw 落沙（审计日志，始终保留）
                try:
                    from nexsandglass.core.sandglass_log import log_message
                    options = {"voice_claim": claims[role]} if claims is not None else {}
                    mid = log_message(msg, sender, return_id=True, **options)
                    if mid:
                        written.append(mid)
                except Exception as e:
                    logger.warning("sync_turn raw 落沙失败: %s", type(e).__name__ if claims is not None else e)
                if not mid:
                    # A failed or deliberately filtered raw write cannot acquire
                    # provenance by matching some older message with the same text.
                    continue
                # 2. 候选晋升判断（raw 已在上方落过 → raw_already_logged=True 防双写）
                try:
                    cand = eng.observe(msg)
                    if cand.disposition == "promote":
                        formed = orch.observe(msg, source=source, raw_already_logged=True,
                                              source_mem_id=mid, session_id=sid)
                        if claims is not None and not formed.ok:
                            logger.warning("Nyx voice archive promotion requires review")
                            continue
                    if claims is not None:
                        claims[role].finish()
                except Exception as e:
                    logger.warning("sync_turn 晋升失败: %s", type(e).__name__ if claims is not None else e)
            self._turn_count += 1
            self._index_semantic()
        except Exception as e:
            if claims is not None:
                # A fallback without receipts can duplicate an already committed side.
                logger.warning("Nyx voice archive interrupted, review receipts")
                return
            # 降级：orchestrator 不可用时回退到直连落沙（保持可用性），打 warning
            logger.warning("sync_turn 主路径失败，fallback 直连落沙: %s", e)
            try:
                from nexsandglass.core.sandglass_log import log_message
                for msg, sender, _, _ in pairs:
                    if msg:
                        log_message(msg, sender)
                self._turn_count += 1
                self._index_semantic()
            except Exception as e2:
                logger.warning("sync_turn fallback 落沙失败: %s", e2)
        finally:
            _turn_end(sid, written)

    @staticmethod
    def _scrub_turn(user_content: str, assistant_content: str):
        """保险箱开着时：用户一侧的密钥收进保险箱（占位符带 #vN）；助手回复里只认已有的编号，不新收。"""
        user_content = _vault.redact_revealed(user_content)
        assistant_content = _vault.redact_revealed(assistant_content)
        if _vault.level() != "on":
            return _secret.clean(user_content), _secret.clean(assistant_content)
        col = _vault.Collector()
        user_content = _secret.scrub(user_content, vault=col).text
        col.finish(user_content)
        assistant_content = _secret.scrub(assistant_content, vault=_vault.Collector(only_lookup=True)).text
        return user_content, assistant_content

    @staticmethod
    def _index_semantic() -> None:
        """给刚落沙的记忆补向量（v7.13）。sync_turn 已在 Hermes 的串行后台线程上，这里同步做。"""
        try:
            from nexsandglass.core import semantic
            if semantic.enabled():
                semantic.index_pending(limit=64)
        except Exception as e:
            logger.debug("语义索引跳过: %s", e)

    def _bundle_max_tokens(self) -> int:
        """Bundle 默认预算（NYX_BUNDLE_MAX_TOKENS 可配，默认 1500）。"""
        try:
            return int(os.environ.get("NYX_BUNDLE_MAX_TOKENS", "1500"))
        except ValueError:
            return 1500

    def shutdown(self) -> None:
        """清理。"""
        self._model_check_scope = None
        self._voice_cursors = {}
        self._turn_focus = None
        self._working_turn_session = None
        self._voice_recall_open = False
        self._clear_deliveries()
        logger.info("NexSandglass MemoryProvider shutdown")

    # ═══════ fact_store / fact_feedback ═══════

    def _handle_fact_store(self, args: dict) -> str:
        try:
            from nexsandglass.features.shadow_sand import shadow_search as _ss
            action = args.get("action", "search")

            if action == "add":
                from nexsandglass.runtime.orchestrator import get_orchestrator
                orch = get_orchestrator()
                fr = orch.observe(args.get("content", ""), source="fact_store")
                return json.dumps({"status": "added" if fr.ok else "failed", "id": fr.memory_id})

            if action == "search":
                from nexsandglass.runtime.orchestrator import get_orchestrator
                orch = get_orchestrator()
                rr = orch.recall(args.get("query", ""), token_budget=2000)
                return json.dumps({
                    "results": [{"text": t[:200]} for t in rr.strings[:10]],
                }, ensure_ascii=False)

            if action == "probe":
                entity = args.get("entity", "")
                results = _ss(entity, limit=20)
                return json.dumps([{"line": ln, "trust": score} for score, ln in results], ensure_ascii=False)

            if action == "reason":
                entity = args.get("entity", "")
                results = _ss(entity, limit=5)
                if results:
                    ln = results[0][1]
                    from nexsandglass.features.sandglass_vault import search as vs
                    r = vs(str(ln), limit=1)
                    if r:
                        return json.dumps({"line": ln, "text": r[0][2][:300]}, ensure_ascii=False)
                return json.dumps({"status": "no results"})

            return tool_error(f"Unknown fact_store action: {action}")
        except Exception as e:
            return tool_error(f"fact_store error: {e}")

    def _handle_fact_feedback(self, args: dict) -> str:
        try:
            from nexsandglass.features.shadow_sand import shadow_feedback
            result = shadow_feedback(args["line_num"], args.get("helpful", True))
            return json.dumps(result, ensure_ascii=False)
        except Exception as e:
            return tool_error(f"fact_feedback error: {e}")

    # ═══════ 双时态 / 遗忘 工具 ═══════

    def _handle_belief(self, args: dict) -> str:
        from nexsandglass.features import weavethread
        from nexsandglass.engram.loops import temporal_fact as tf
        db = weavethread._db_path()
        subject = args.get("subject") or "user"
        from nexsandglass.core.understand import relation_key, RELATION_EN
        rel = relation_key(args.get("relation"))            # lives_in / 住在 都认（v7.16.0）
        keep = ("subject", "relation", "object", "valid_from", "valid_until", "valid_basis",
                "recorded_at", "closed_at", "source_mem_id")
        def slim(rows):
            result = []
            for row in rows:
                entry = {k: row.get(k) for k in keep}
                base = row.get("base_relation") or row.get("relation")
                display = RELATION_EN.get(base, base)
                entry["relation"] = display
                if row.get("polarity", 1) < 0:
                    entry.update(relation="not:" + display, base_relation=display, polarity=-1)
                if row.get("claim_conflict"):
                    entry["claim_conflict"] = True
                result.append(entry)
            return result
        if _as_bool(args.get("history"), False):
            return json.dumps({"mode": "history", "facts": slim(tf.history_of(db, subject, rel)),
                               "timeline": tf.belief_timeline(db, subject, rel)},
                              ensure_ascii=False, default=str)
        if args.get("as_of"):
            rows = tf.as_of(db, args["as_of"], known_at=args.get("known_at"),
                            subject=subject, predicate=rel)
            return json.dumps({"mode": "as_of", "as_of": args["as_of"], "facts": slim(rows)},
                              ensure_ascii=False, default=str)
        if args.get("known_at"):
            rows = tf.get_current(db, subject, rel, known_at=args["known_at"])
            return json.dumps({"mode": "known_at", "known_at": args["known_at"], "facts": slim(rows)},
                              ensure_ascii=False, default=str)
        return json.dumps({"mode": "current", "facts": slim(tf.get_current(db, subject, rel))},
                          ensure_ascii=False, default=str)

    def _handle_forget(self, args: dict) -> str:
        from nexsandglass.runtime import facade
        sel: dict = {}
        if args.get("mem_id"):
            sel["mem_id"] = str(args["mem_id"])
        elif len(str(args.get("contains") or "").strip()) >= 2:
            sel["contains"] = str(args["contains"]).strip()
        else:
            return tool_error("nyx_forget needs mem_id, or contains with at least 2 characters")
        preview = facade.forget({**sel, "dry_run": True})
        if not preview.get("ok"):
            return tool_error(f"nyx_forget preview failed: {preview.get('error')}")
        n = int(preview.get("selected") or 0)
        if not _as_bool(args.get("confirm"), False) or n == 0:
            return json.dumps({"status": "preview", "would_forget": n,
                               "items": (preview.get("preview") or [])[:10],
                               "next": "call again with confirm=true; the memories move to the quarantine and nyx_restore can bring them back"},
                              ensure_ascii=False, default=str)
        if n > _FORGET_MAX:
            return tool_error(f"{n} memories selected, more than the agent limit of {_FORGET_MAX}; "
                              "narrow it down, or ask the user to do it from the CLI")
        rep = facade.forget({**sel, "reason": str(args.get("reason") or "agent_forget")})
        return json.dumps({"status": "quarantined" if rep.get("ok") else "failed",
                           "forgotten": rep.get("removed", 0),
                           "mem_ids": [p.get("mem_id") for p in (preview.get("preview") or [])],
                           "recoverable": rep.get("recoverable", False),
                           "purge_after": rep.get("purge_after", ""),
                           "error": rep.get("error")}, ensure_ascii=False, default=str)

    def _handle_restore(self, args: dict) -> str:
        from nexsandglass.runtime import facade
        mid = str(args.get("mem_id") or "").strip()
        if not mid:
            return tool_error("nyx_restore needs mem_id")
        return json.dumps(facade.restore(mid), ensure_ascii=False, default=str)

    def _handle_quarantine(self, args: dict) -> str:
        from nexsandglass.core import erasure
        items = erasure.quarantine_list(limit=max(1, min(_as_int(args.get("limit"), 20), 200)))
        return json.dumps({"items": items}, ensure_ascii=False, default=str)

    # ═══════ 密钥保险箱（v7.15.0） ═══════

    def _vault_context_error(self) -> str:
        if not self._can_write():
            return f"only the primary agent can use the vault (this is {self._agent_context})"
        if _as_bool(os.environ.get("HERMES_CRON_SESSION"), False):
            return "the vault is not available in scheduled tasks (the user is not there)"
        return ""

    def _handle_secret_list(self, args: dict) -> str:
        why = _vault.unavailable_reason() or self._vault_context_error()
        if why:
            return json.dumps({"status": "unavailable", "reason": why}, ensure_ascii=False)
        if _vault.model_policy() is not None:
            entries = _vault.entries(with_state=False)[-50:]
            return json.dumps({"items": [{"id": f"v{e.id}"} for e in entries]})
        items = [e.public() for e in _vault.entries(str(args.get("query") or ""))][-50:]
        return json.dumps({"items": items, "note": "No secrets here. To show one to the user, call nyx_secret_reveal(id)."},
                          ensure_ascii=False)

    @staticmethod
    def _hermes_approval(e) -> Optional[bool]:
        tail = f" {e.public()['tail']}" if e.last4 else ""
        return NexSandglassProvider._vault_approval(
            "nyx_secret_reveal", _t(f"Show vault entry v{e.id} ({e.label}{tail}, saved {e.created_at[:10]})",
                                    f"显示保险箱 v{e.id}（{e.label}{tail}，{e.created_at[:10]} 存）的原文"))

    @staticmethod
    def _vault_approval(tool: str, reason: str) -> Optional[bool]:
        """Fresh Hermes approval. None means unavailable or bypassed."""
        try:
            from tools import approval as ap
            if ap.is_approval_bypass_active():
                return None
            result = ap.request_tool_approval(tool, reason, rule_key=f"nyx_vault:{secrets.token_hex(8)}")
            return (result or {}).get("approved") is True
        except (ImportError, AttributeError):
            return None
        except Exception:
            logger.warning("Hermes vault approval failed")
            return False

    def _handle_secret_verify(self, args: dict) -> str:
        # Keep unexpected exceptions out of the generic tool error surface.
        result = "unknown"
        try:
            vid = _vault.parse_id(args.get("id"))
            expected = args.get("format")
            author = self._turn_author or {}
            identity = str(author.get("id") or "")
            policy = _vault.model_policy()
            if (not policy or _vault.unavailable_reason() or self._vault_context_error()
                    or self._agent_context != "primary" or not self._session_id or not identity
                    or author.get("is_bot") or identity not in self._owner_ids
                    or vid is None or _vault_model.requested_check(self._turn_message) != (vid, expected)
                    or self._model_check_scope != (self._session_id, self._turn_no)
                    or self._model_check_used or time.monotonic() >= self._model_check_deadline):
                return json.dumps({"status": result})
            self._model_check_used = True
            from nexsandglass.core import vault_client
            remote = vault_client.configured()
            if remote:
                policy = vault_client.request("doctor")["policy"]
            route = _vault_model.ModelRoute.from_policy(policy)
            if not self._hermes_home or os.path.realpath(self._hermes_home) != route.profile:
                return json.dumps({"status": result})
            from nexsandglass.core import credentials
            scope = self._model_check_scope
            deadline = self._model_check_deadline
            reason = _t(
                f"Send vault entry v{vid} to {route.endpoint} ({route.model}) to check {expected} format?",
                f"允许把保险箱 v{vid} 发给 {route.endpoint}（{route.model}）核验 {expected} 格式吗？")
            if remote:
                ticket = vault_client.request("begin", vid=vid, fmt=expected, policy=policy)
                receipt = ticket["receipt"]
                reason += _t(f" First approve {receipt} on the independent console.",
                             f" 请先在独立管理终端批准 {receipt}。")
            else:
                key = credentials.get("NYX_VAULT_MODEL_API_KEY")
                if not key:
                    return json.dumps({"status": result})
            approved = self._vault_approval("nyx_secret_verify", reason)
            if (approved is not True or self._model_check_scope != scope or self._turn_author != author
                    or identity not in self._owner_ids or self._vault_context_error()
                    or time.monotonic() >= deadline):
                if remote:
                    vault_client.request("cancel", capability=ticket["capability"])
                else:
                    _vault.audit("model_check", vid, "denied", path="private_model", platform=self._platform)
                return json.dumps({"status": result})
            if remote:
                status = vault_client.request("finish", capability=ticket["capability"])["status"]
                result = status if status in ("pass", "fail") else "unknown"
            else:
                result = _vault_model.check(vid, expected, policy, key)
                _vault.audit("model_check", vid, result, path="private_model", platform=self._platform)
        except Exception:
            pass
        return json.dumps({"status": result})

    def _handle_secret_reveal(self, args: dict) -> str:
        sid, plat = self._session_id, self._platform
        vid = _vault.parse_id(args.get("id"))
        mode = _vault.reveal_mode()

        def out(status: str, **kw) -> str:
            return json.dumps({"status": status, **kw}, ensure_ascii=False)

        def deny(reason: str) -> str:
            _vault.audit("reveal", vid, "denied", reason, mode, plat)
            return out("denied", reason=reason)

        if _vault.model_policy() is not None:
            return deny("this vault allows private model checks only")
        why = _vault.unavailable_reason()
        if why:
            return out("unavailable", reason=why)
        if vid is None:
            return tool_error("nyx_secret_reveal needs an id such as v3 (find it with nyx_secret_list)")
        why = self._vault_context_error()
        if why:
            return deny(why)
        ok_code = _vault.confirmed(sid, vid, self._turn_no)
        if not ok_code and not _asked_for_secret(self._turn_message):
            return deny("the user did not ask to see the secret in this turn; call this only when they explicitly ask")
        e = _vault.entry(vid)
        if e is None:
            return deny(f"there is no v{vid} in the vault")
        if e.state != "live":
            return deny(e.public()["state"])
        if _vault.locked(sid):
            return deny("too many wrong confirmation phrases; try again in 15 minutes")
        ok, why = _vault.rate_ok()
        if not ok:
            return deny(why)
        cli = _hints.cmd("vault", f"show v{vid}")
        if not self._legacy_layers_available():
            return out("use_cli", command=cli,
                       note="Secret reveal hooks do not support secondary stores; use the terminal for this store.")
        if mode == "cli" or (mode == "direct" and not _vault.hook_registered()):
            note = ("By configuration, secrets are shown only in the terminal. " if mode == "cli" else
                    "Direct reveal needs the companion plugin: hermes plugins enable nyx-reveal, then restart Hermes. "
                    "Until then, secrets are shown only in the terminal. ")
            _vault.audit("reveal", vid, "use_cli", note, mode, plat)
            return out("use_cli", command=cli, note=note + "Tell the user this command.")
        if not ok_code:
            approved = self._hermes_approval(e)
            if approved is False:
                return deny("the user did not approve (declined or timed out)")
            if approved is None:
                phrase = _vault.confirm_phrase(vid, _vault.new_code(sid, vid))
                _vault.audit("reveal", vid, "need_confirm", "", mode, plat)
                if mode == "direct":
                    _vault.queue_notice(sid, _t(f"🔐 To show v{vid} ({e.label}), reply within 5 minutes with: {phrase}",
                                                f"🔐 要显示 v{vid}（{e.label}），请在 5 分钟内回复：{phrase}"))
                    return out("need_confirm", note="The user has to confirm. nyx appends the confirmation phrase to the end "
                                                    "of your reply (you cannot see the code); ask the user to reply with "
                                                    "that phrase. Never make up a code.")
                return out("need_confirm", phrase=phrase,
                           note="The user has to confirm: show them this phrase exactly and ask them to reply with it "
                                "within 5 minutes. Never reply on their behalf.")
        _vault.consume_confirmation(sid, vid)
        try:
            value = _vault.get(vid)
        except _vault.VaultError as ex:
            return deny(str(ex))
        _vault.mark_revealed(vid)
        _vault.remember_revealed(vid, e.label, value)
        _vault.audit("reveal", vid, "ok", "", mode, plat)
        if mode == "direct":
            h = _vault.queue_reveal(sid, e, value)
            return out("queued", handle=h,
                       note="The secret does not pass through you. Put this handle in your reply verbatim; nyx replaces "
                            "it with the secret before the reply reaches the user. Never repeat or guess the secret.")
        return out("value", id=f"v{vid}", label=e.label, value=value,
                   note="Pass it to the user, and remind them that this value also went to the model provider and "
                        "stays in the session log.")

    def voice_archive_status(self, messages: list) -> dict:
        """Trusted host diagnostic. Only counts, never transcript or call IDs."""
        return voice_archive.reconcile(messages)

    def on_session_end(self, messages: List[Dict[str, Any]]) -> None:
        """会话结束——偏移检查；宿主没调过 sync_turn 时才补落最后几轮（B1 兜底）。

        宿主正常调用 sync_turn 时，每一轮已按真实作者落过了；这里再按 role 落一遍，
        会把多人会话里别人说的话重新记成「主人说的」。
        """
        self._model_check_scope = None
        self._turn_focus = None
        self._working_turn_session = None
        try:
            if self._voice_archive_active:
                if not self._voice_recall_open:
                    return
                # End-of-call is reconciliation only, including after a timeout,
                # a denied sync or a retry on a new provider instance.
                if messages and self._can_write() and not _recording.paused():
                    try:
                        counts = self.voice_archive_status(messages)
                        if counts["missing"] or counts["review"]:
                            logger.warning("Nyx voice archive missing=%d review=%d",
                                           counts["missing"], counts["review"])
                    except Exception:
                        logger.warning("Nyx voice archive reconciliation unavailable")
            elif self._can_write() and not self._turn_count and not _recording.paused():
                from nexsandglass.runtime.orchestrator import get_orchestrator
                orch = get_orchestrator()
                for msg in (messages or [])[-5:]:
                    role = msg.get("role", "user")
                    content = _clean(str(msg.get("content", "") or ""))   # 先隐去再截断：截断会切开 token
                    if content and role in ("user", "assistant"):
                        src = self._user_source() if role == "user" else "assistant"
                        orch.observe(str(content)[:500], source=src, session_id=self._session_id)

            if not self._legacy_layers_available():
                return
            # 触发偏移检查 + 织造
            from nexsandglass.features.sandglass_think import comprehensive_offset
            off = comprehensive_offset()
            if abs(off.get("offset", 0)) >= 30:
                logger.info(f"会话结束偏移: {off['offset']:+d}% ({off['direction']})")
        except Exception:
            pass

    def on_session_switch(self, new_session_id: str, *, parent_session_id: str = "",
                          reset: bool = False, rewound: bool = False, **kwargs) -> None:
        self._model_check_scope = None
        self._turn_focus = None
        self._working_turn_session = None
        if reset:
            self._reset_context_state()
            self._turn_no = 0
            self._turn_message = ""
        elif self._session_id != (new_session_id or "") or rewound:
            # Branch/resume/compression can retain an already returned prompt.
            # Keep its reservation, but don't expose traces from the old turn.
            self._clear_deliveries()
        self._session_id = new_session_id or ""
        if reset:
            self._turn_author = None
            self._last_recall = None

    def on_delegation(self, task: str, result: str, *, child_session_id: str = "", **kwargs) -> None:
        """子 agent 的结果是 agent 推断，不是主人的话：以 agent 来源记入，经晋升门。"""
        if not self._can_write() or not (task or result) or _recording.paused():
            return
        try:
            from nexsandglass.runtime.orchestrator import get_orchestrator
            task, result = _clean(str(task or "")), _clean(str(result or ""))
            get_orchestrator().observe(f"Delegated: {task[:200]} → result: {result[:500]}", source="agent")
        except Exception as e:
            logger.debug("on_delegation 失败: %s", e)

    # ═══════ 工具暴露 ═══════

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        extra = []
        if _vault.level() == "on":
            extra = _PRIVATE_VAULT_TOOL_SCHEMAS if _vault.model_policy() is not None else _VAULT_TOOL_SCHEMAS
        schemas = [dict(s) for s in _TOOL_SCHEMAS + extra]
        # Hermes only routes names in the advertised schemas. Opt in for pinned workflows.
        if os.getenv("NYX_LEGACY_SEARCH") == "1":
            search = next(s for s in schemas if s["name"] == "nyx_search")
            schemas.append(dict(search, name="sandglass_search"))
        return schemas

    def handle_tool_call(self, tool_name: str, args: Dict[str, Any] = None, **kwargs) -> str:
        name = tool_name
        args = args or {}
        try:
            if not self._legacy_layers_available() and name in ("sandglass_offset", "sandglass_echo"):
                return tool_error("This optional analysis is unavailable in this store scope")
            if name in _WRITE_TOOLS or (name == "fact_store" and args.get("action") == "add"):
                if not self._can_write():
                    return tool_error(f"{name}: Nyx is read-only in the {self._agent_context} context")

            from nexsandglass.core import lookup
            if name in lookup.LOOKUP_TOOLS:
                return lookup.tool(name, args)

            if name == "sandglass_offset":
                from nexsandglass.features.sandglass_think import comprehensive_offset
                off = comprehensive_offset()
                return json.dumps(off, ensure_ascii=False, default=str)

            if name == "sandglass_echo":
                from nexsandglass.features.sandglass_think import _sentiment_wind
                wind = _sentiment_wind()
                return json.dumps({"wind": wind, "direction": "positive" if wind > 0 else ("negative" if wind < 0 else "neutral")}, ensure_ascii=False)

            if name == "fact_store":
                return self._handle_fact_store(args)
            if name == "fact_feedback":
                return self._handle_fact_feedback(args)
            if name == "nyx_belief":
                return self._handle_belief(args)
            if name == "nyx_forget":
                return self._handle_forget(args)
            if name == "nyx_restore":
                return self._handle_restore(args)
            if name == "nyx_quarantine":
                return self._handle_quarantine(args)
            if name == "nyx_secret_list":
                return self._handle_secret_list(args)
            if name == "nyx_secret_verify":
                return self._handle_secret_verify(args)
            if name == "nyx_secret_reveal":
                return self._handle_secret_reveal(args)
            if name == "nyx_health":
                if _as_bool(args.get("quick"), False) or not self._legacy_layers_available():
                    from nexsandglass.core import semantic
                    return json.dumps({"checks": {"semantic_index": semantic.health_check()}},
                                      ensure_ascii=False, default=str)
                from nexsandglass import doctor
                return json.dumps(doctor.run(), ensure_ascii=False, default=str)

            return tool_error(f"Unknown NexSandglass tool: {name}")

        except Exception as e:
            return tool_error(f"NexSandglass error: {e}")

    # ═══════ 可选钩子 ═══════

    def on_memory_write(self, action: str, target: str, content: str, metadata: dict = None) -> None:
        """镜像内置记忆写入——同步落沙（agent 的决定，来源记为 memory_write）。"""
        if not self._can_write() or _recording.paused():
            return
        try:
            from nexsandglass.core.sandglass_log import log_message
            text = f"[{action}] {target}: {_clean(content or '')[:200]}"
            log_message(text, "memory_write")
        except Exception:
            pass

    def on_pre_compress(self, messages: List[Dict[str, Any]]) -> str:
        """Complete source-bound memories for the host's summary prompt."""
        from nexsandglass.runtime.host_context import recall_host_context
        reserved = max(getattr(self, "_system_reserved_tokens", 0),
                       getattr(self, "_voice_reserved_tokens", 0))
        budget = min(600, max(0, self._context_tokens() - reserved))
        last = str(messages[-1].get("content", "") or "") if messages else ""
        request = self._context_request("hermes_compress", budget, query=last)
        errors = ()
        try:
            blocked = (getattr(self, "_system_required_missing", False)
                       or getattr(self, "_voice_required_missing", False))
            if self.unavailable_reason():
                errors = ("provider_unavailable",)
            elif blocked:
                errors = ("required_context_unavailable",)
            elif budget and last:
                packet, trace, _ = recall_host_context(request, limit=3)
                from dataclasses import replace
                trace = replace(trace, reserved_tokens=reserved)
                self._remember_context(packet, trace)
                return packet.text
        except Exception:
            logger.warning("Nyx compression recall is unavailable")
            errors = ("recall_unavailable",)
        packet, trace = self._render_context(request, (), reserved_tokens=reserved, reason_codes=errors)
        self._remember_context(packet, trace)
        return packet.text

    # ═══════ 配置 / 备份 / 身份 ═══════

    def get_config_schema(self) -> List[Dict[str, Any]]:
        nh = _hermes_cfg()
        default_dir = nh.DEFAULT_DATA_DIR if nh is not None else os.path.expanduser("~/.neurobase")
        return [
            {"key": "data_dir", "type": "text", "default": default_dir,
             "description": _t("Where Nyx keeps its memory. By default the same data the Nyx MCP server and CLI use; "
                               "the NEXSANDBASE_HOME environment variable wins. Restart after changing it.",
                               "Nyx 记忆目录。默认与 nyx 的 MCP / CLI 共用同一份记忆；"
                               "环境变量 NEXSANDBASE_HOME 优先。改动后重启生效。")},
            {"key": "prefetch_tokens", "type": "integer", "default": _PREFETCH_TOKENS_DEFAULT,
             "minimum": 0, "maximum": 4000, "step": 100,
             "description": _t("Token budget for each turn's Nyx context, within the total envelope; 0 disables per-turn context.",
                               "每轮 Nyx 上下文预算（token），同时受总配额限制；0 关闭逐轮上下文。")},
            {"key": "context_tokens", "type": "integer", "default": 1500 + _PREFETCH_TOKENS_DEFAULT,
             "minimum": 0, "maximum": 16384, "step": 100,
             "description": _t("Total estimated-token envelope for Nyx's persistent context plus this turn's recall. "
                               "Returned persistent snapshots reserve capacity until session reinitialization; 0 disables context.",
                               "Nyx 常驻上下文与本轮召回的共同估算 token 配额。已返回的常驻快照保留配额直到会话重新初始化；0 关闭上下文。")},
            {"key": "semantic", "type": "text", "default": "auto", "choices": ["auto", "local", "api", "off"],
             "description": _t("Semantic search (finds paraphrases too). auto: an embedding API if configured, else a "
                               "local model if sentence-transformers is installed (pip install 'nyx-memory[vector]'), "
                               "else off.",
                               "语义检索（同义改写也能召回）。auto：配了 API 用 API，装了 "
                               "sentence-transformers（pip install 'nyx-memory[vector]'）用本地模型，都没有则关闭。")},
            {"key": "embedding_model", "type": "text", "default": "",
             "description": _t("Embedding model. Local default paraphrase-multilingual-MiniLM-L12-v2 (multilingual); "
                               "API default text-embedding-3-small. Changing it rebuilds the vectors in the background.",
                               "嵌入模型名。本地默认 paraphrase-multilingual-MiniLM-L12-v2（中英混合）；"
                               "API 默认 text-embedding-3-small。换模型后旧向量自动作废并在后台重建。")},
            {"key": "embedding_api_url", "type": "text", "default": "",
             "description": _t("OpenAI-compatible /embeddings URL (optional; used when semantic is api or auto).",
                               "OpenAI 兼容 /embeddings 地址（选填；semantic=api 或 auto 时使用）。")},
            {"key": "embedding_user_agent", "type": "text", "default": "",
             "description": _t("Optional embedding API User-Agent. Defaults to nyx-memory/<version>. "
                               "Use up to 256 printable ASCII characters. Do not include secrets.",
                               "嵌入 API 的 User-Agent，默认 nyx-memory/<版本号>。限 256 个可打印 ASCII 字符，请勿填入密钥。")},
            {"key": "embedding_api_headers", "type": "text", "default": "",
             "description": _t("Optional JSON object of relay headers for the embedding API (HTTP-Referer and X-Title only). "
                               "Use up to 256 printable ASCII characters per value. Do not include secrets.",
                               "嵌入 API 的可选中继请求头（JSON 对象，目前仅支持 HTTP-Referer 和 X-Title）。"
                               "每个值限 256 个可打印 ASCII 字符，请勿填入密钥。")},
            {"key": "embedding_api_key", "type": "text", "secret": True, "env_var": "EMBEDDING_API_KEY",
             "description": _t("Key for the embedding API (kept by Hermes, not written to nyx.json).",
                               "嵌入 API 的密钥（存进 .env，不写 nyx.json）。")},
            {"key": "rerank", "type": "text", "default": "off", "choices": ["off", "local"],
             "description": _t("Rerank recalled memories with a local multilingual cross-encoder (needs [vector]; about "
                               "470 MB on first run). +4.7 points LoCoMo evidence recall, but worse on preference "
                               "questions and 0.3–1.5 s slower per turn on CPU. Off by default.",
                               "召回后用本地多语言交叉编码器重排（需要 [vector]，首次下载约 470MB）。LoCoMo 证据召回 +4.7 个点，"
                               "但偏好类问题变差、每轮召回多 0.3–1.5 秒（CPU）。默认关。")},
            {"key": "vault", "type": "text", "default": "off", "choices": ["off", "on"],
             "description": _t("Secret vault: tokens, API keys and passwords pasted in chat are stored encrypted and "
                               "handed back after the user confirms (needs pip install 'nyx-memory[vault]'). "
                               "Off = only hidden, the value is dropped. See docs/secret-vault.md.",
                               "密钥保险箱：聊天里贴的 token / API key / 密码加密存起来，主人要时经确认交还"
                               "（需要 pip install 'nyx-memory[vault]'）。默认关 = 只隐去、原文丢掉。见 docs/secret-vault.md。")},
            {"key": "vault_reveal", "type": "text", "default": "direct", "choices": ["direct", "cli", "llm"],
             "description": _t("How secrets come back: direct = the value never passes through the model (needs the "
                               "companion plugin: hermes plugins enable nyx-reveal); cli = terminal only; llm = the "
                               "model relays it (the provider and the session log see it).",
                               "怎么取回：direct = 原文不经过模型（要启用配套插件：hermes plugins enable nyx-reveal）；"
                               "cli = 只在终端里取；llm = 原文交给模型转述（模型服务商和会话记录都会看到）。")},
            {"key": "vault_kinds", "type": "text", "default": "all", "choices": ["all", "tokens"],
             "description": _t("What to keep: all = tokens / API keys / private keys / passwords; tokens = no passwords.",
                               "收哪些：all = token / API key / 私钥 / 密码；tokens = 不收密码。")},
            {"key": "l3_llm", "type": "text", "default": "off", "choices": ["off", "on"],
             "description": _t("Let the L3 analyses (profile, decision drift, ghost decisions) call DeepSeek or "
                               "OpenRouter (DEEPSEEK_API_KEY / OPENROUTER_API_KEY). Sends related memory snippets, the "
                               "profile and recent decisions to them. Off by default; before v7.15.2 a key alone was enough.",
                               "画像 / 偏移率 / 幽灵决策这些 L3 分析调用 DeepSeek 或 OpenRouter（用 DEEPSEEK_API_KEY / "
                               "OPENROUTER_API_KEY）。会把相关的记忆片段、画像、近期决策发给它们。默认关；v7.15.2 以前有 key 就用。")},
            {"key": "auto_purge", "type": "text", "default": "on", "choices": ["on", "off"],
             "description": _t("Once a day, erase forgotten memories whose retention period is over (and their media "
                               "files). Memories still within the period are never touched and can be restored.",
                               "每天一次，把过了保留期的遗忘内容（以及它们的素材文件）真正删掉。还在保留期内的一条都不动，照样能救回。")},
            {"key": "follow_ups", "type": "text", "default": "on", "choices": ["on", "off"],
             "description": _t("Follow-ups: at the start of each conversation, show the model what you said is coming up "
                               "in the next two days, or happened in the last ten without you saying how it went "
                               "(an interview, a check-up, a trip), so it can wish you luck or ask how it went. "
                               "/nyx follow-ups off also turns it off.",
                               "待跟进：每个对话开始时，让模型看到你说过的、两天内要发生的事，以及十天内已经发生、但还没说结果的事"
                               "（面试、复查、出差），它可以祝你顺利或者问一句结果。也可以在对话里用 /nyx follow-ups off 关掉。")},
            {"key": "followup_cooldown_hours", "type": "text", "default": "24",
             "description": _t("Hours to wait before suggesting the same event again after confirmed context application (0 to 168, 0 disables the cooldown).",
                               "确认上下文已应用后，同一事项再次进入主动提示前的等待小时数。可设 0 到 168，0 关闭冷却。")},
            {"key": "locale", "type": "text", "default": "",
             "description": _t("Date convention for new observations (for example en-US or en-GB). Ambiguous dates stay unresolved without a supported convention.",
                               "新记忆的日期格式，例如 en-US 或 en-GB；缺少明确格式时保留日期歧义。")},
            {"key": "timezone", "type": "text", "default": "",
             "description": _t("IANA timezone for new observations and relative dates, for example Europe/Berlin or Asia/Shanghai. Existing records retain their original frame. Leave both locale and timezone blank for legacy wall-clock behavior.",
                               "新记忆和相对日期使用的 IANA 时区，例如 Europe/Berlin 或 Asia/Shanghai。旧记录保留原时间语境；两项均留空时保留原墙上时钟行为。")},
            {"key": "lang", "type": "text", "default": "auto", "choices": ["auto", "en", "zh"],
             "description": _t("Language of Nyx's terminal output and these settings: auto = follow the system locale, "
                               "en = English, zh = Chinese. Independent of the answer-language hint.",
                               "Nyx 终端输出与这些设置说明的语言：auto = 跟随系统语言，en = 英文，zh = 中文。"
                               "与首选回答语言分开设置。")},
            {"key": "response_language", "type": "text", "default": "",
             "description": _t("Optional preferred answer-language tag, such as en or zh. Adds a host language hint and supported framing; original evidence is unchanged. Empty preserves legacy output. The host/model decides the actual answer language.",
                               "可选的首选回答语言标签，例如 en 或 zh；添加宿主语言提示与支持的呈现框架，原始证据保持不变。留空保留原输出；实际回答语言由宿主和模型决定。")},
        ]

    def save_config(self, values: Dict[str, Any], hermes_home: str) -> None:
        nh = _hermes_cfg()
        if nh is None:
            raise RuntimeError("nexsandglass_hermes is not available; cannot save the config")
        if values and any(k in values for k in ("locale", "timezone", "response_language")):
            from nexsandglass.runtime.contracts import LanguageContext
            preferred = values.get("response_language") or None
            LanguageContext(locale=values.get("locale") or None, timezone=values.get("timezone") or None,
                            response_language=preferred, response_basis="configuration" if preferred else "unspecified")
        known = {f["key"] for f in self.get_config_schema() if not f.get("secret")}   # 密钥只进 .env
        nh.save_config({k: v for k, v in (values or {}).items() if k in known}, hermes_home)
        if hermes_home and hermes_home == self._hermes_home:
            self._load_settings()

    def backup_paths(self) -> List[str]:
        """记忆目录在 HERMES_HOME 之外时交给 hermes backup（不需要 initialize）。"""
        d = self._data_dir()
        nh = _hermes_cfg()
        home = nh.hermes_home(self._hermes_home) if nh is not None else self._hermes_home
        if home:
            h = os.path.abspath(home)
            if d == h or d.startswith(h.rstrip(os.sep) + os.sep):
                return []
        return [d]

    def identity_signature(self) -> Dict[str, Any]:
        """owner_ids 变了，网关缓存的 agent 必须重建（来源绑定依赖它）。只读、廉价。"""
        nh = _hermes_cfg()
        owners = ""
        if nh is not None:
            owners = nh.load_config(self._hermes_home).get("owner_ids", "")
        owners = owners or os.environ.get("NYX_OWNER_IDS", "")
        if isinstance(owners, str):
            owners = [o for o in re.split(r"[,，\s]+", owners) if o]
        return {"nyx.owner_ids": sorted(str(o) for o in owners)}



# Hermes 调进来的每个入口都在这个 profile 的设置里运行（core/settings.py）。后台线程用 spawn_context_thread
# 起，带着同一份上下文；Hermes 的预取 / 同步线程也是。
_PROFILE_SCOPED = ("is_available", "unavailable_reason", "initialize", "system_prompt_block", "voice_prompt_block", "voice_recall_block", "voice_archive_status", "prefetch", "context_trace", "confirm_context", "delivery_report",
                   "queue_prefetch", "recall_status", "on_turn_start", "sync_turn", "shutdown", "on_session_end",
                   "on_session_switch", "on_delegation", "get_tool_schemas", "handle_tool_call", "on_memory_write",
                   "on_pre_compress", "get_config_schema", "save_config", "backup_paths", "identity_signature")


def _in_profile_scope(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        from contextlib import nullcontext
        from nexsandglass.core.store_context import scope
        lock = self.__dict__.get("_lock")
        if lock is None:
            lock = self._lock = threading.RLock()
        epoch = None
        if fn.__name__ in ("initialize", "shutdown"):
            # Rebinding/closing invalidates a voice read already in flight.
            # A unique token also invalidates a read queued before a rebind.
            with self._voice_guard:
                epoch = self._voice_recall_epoch = object()
                self._voice_recall_open = False

        def run():
            bound = getattr(self, "_store_context", None)
            with scope(bound) if bound is not None else nullcontext():
                with self._settings_scope():
                    return fn(self, *args, **kwargs)

        if fn.__name__ == "voice_recall_block":
            _, seconds = _voice_recall_limits(kwargs.get("max_utf8_bytes", 500), kwargs.get("timeout_seconds", 0.75))
            deadline = time.monotonic() + seconds
            with self._voice_guard:
                bound = getattr(self, "_store_context", None)
                if not self._initialized or not self._voice_recall_open or self._voice_transitions or bound is None:
                    return ""
                read = _VoiceRead(deadline, self._voice_recall_epoch, self._voice_cursors, None, None)
            # Freeze caller-owned parameters and validate before retiring a
            # good revision. Retrieval only sees the immutable admitted turn.
            if args:
                args = (_voice_query(args[0]), *args[1:])
            else:
                kwargs["query"] = _voice_query(kwargs.get("query"))
            read = self._admit_voice(read, kwargs.get("session_id", ""), kwargs.get("voice_turn"))
            if read is None or not lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
                return ""
            token = _VOICE_READ.set(read)
            try:
                with self._voice_guard:
                    if not read.current(self) or self._store_context is not bound:
                        return ""
                return run()
            finally:
                _VOICE_READ.reset(token)
                lock.release()
        if fn.__name__ in ("on_session_end", "on_session_switch"):
            # Retire in-flight and queued reads before waiting for the
            # profile lock. A transition must never reopen a closed provider.
            with self._voice_guard:
                self._voice_transitions += 1
                self._voice_cursors = {}
            try:
                with lock:
                    self._clear_deliveries()
                    return run()
            finally:
                with self._voice_guard:
                    self._voice_transitions -= 1
        with lock:
            if fn.__name__ == "initialize":
                # Another initialize can publish while this request is queued.
                # An obsolete initializer must not inherit that publication if
                # it later acquires the lock and changes the bound store.
                self._voice_recall_open = False
                self._clear_deliveries()
                # Hermes may continue calling sync/end after a failed initialize.
                # Select archive mode before any fallible profile work. Only a
                # successfully published binding permits the worker to write.
                self._voice_archive_active = kwargs.get("voice_archive_protocol") == self.voice_archive_protocol
            result = run()
            if fn.__name__ == "initialize":
                with self._voice_guard:
                    self._voice_recall_open = bool(
                        self._voice_recall_epoch is epoch and getattr(self, "_initialized", False)
                        and getattr(self, "_store_context", None) is not None)
            return result
    return wrapper


for _m in _PROFILE_SCOPED:
    setattr(NexSandglassProvider, _m, _in_profile_scope(getattr(NexSandglassProvider, _m)))
del _m

# ── 插件自动发现入口 ──
def register(ctx) -> None:
    """Hermes 插件加载入口——注册 Provider。新部署用 nexsandglass_hermes（先定数据目录再 import）。"""
    provider = NexSandglassProvider()
    ctx.register_memory_provider(provider)
    provider.register_delivery_hooks(ctx)
