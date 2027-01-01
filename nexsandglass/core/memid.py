"""
core/memid.py — ID 中枢（Identity Hub）

解决的问题
==========
在此模块之前，Nyx 用 **sandglass.txt 的物理行号** 作为记忆的事实主键：

  - shadow_sand.trust / entities / fact_tags   以 line_num 为键
  - weavethread.wthread_triples.source_line    以 line_num 为来源
  - sandglass.db (FTS5) 的 rowid               以 line_num 为 rowid
  - sandglass.idx 倒排                          token -> [line_num, ...]

行号有三个致命性质：

  1. **不是写入方分配的**。log_message() 追加文件时并不知道自己写的是第几行，
     于是 shadow_index() 用 `SELECT COUNT(*) FROM trust + 1` 猜。一旦某次
     shadow_index 抛异常被 log_message 吞掉（v7.3 修的 `database is locked`
     正是这种场景），计数就永久少一，**之后每一条记忆的 provenance 全部错位一格**，
     静默且不可恢复。
  2. **删除即位移**。删掉第 N 行，N 之后所有记忆的主键全部改变。这就是
     facade.forget() 只敢动 engram_store.jsonl、不敢碰 sandglass.txt 的根因，
     也是"说了忘记但还记得"这个 bug 的根因。
  3. **跨库不可校验**。行号是个裸整数，指错了也看不出来。

本模块引入稳定标识 `mem_id`，把"身份"从"位置"里剥离出来。

设计
====
单一 ID 分配点，单库 `nyx.db`：

    memories(
      mem_id       TEXT PRIMARY KEY,   -- m_<sha1(ts|sender|text)[:16]>，内容确定
      seq          INTEGER UNIQUE,     -- 单调递增序号，删除不回收、不重排
      ts, sender, text,
      content_hash TEXT,               -- sha1(text)，幂等/去重
      line_num     INTEGER,            -- 写入当时的 txt 行号（仅供迁移与审计）
      deleted_at   TEXT                -- tombstone，逻辑删除
    )

三条铁律：

  A. **协调分配**：allocate() 在 *同一把文件锁* 内完成「INSERT memories」+
     「append sandglass.txt」。普通写入/提交异常会回滚 DB，并撤销本次追加的字节，
     不保留半条记录。进程中断/掉电仍须通过 verify / repair 检查恢复，文件锁不是跨文件事务。
  B. **确定性 ID**：mem_id 由 (ts, sender, text) 哈希得出，因此迁移脚本可重复
     运行而不产生新 ID（幂等），同一条记忆在任何库里算出来都一样。
  C. **只增不改**：seq 单调递增。删除写 deleted_at，不物理挪动任何既有记录，
     所以 forget 可以真删而不破坏别人的主键。

兼容
====
resolve() 接受历史上所有 ID 形态（裸行号 / "shadow:12" / "engram:<ts>" / mem_id），
统一解析为 mem_id。各子系统可以逐个迁移，不必一次改完。

纯 stdlib，零依赖。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

from nexsandglass.core.sandglass_paths import _NB
from nexsandglass.core import provenance as _prov
from nexsandglass.core import prodguard as _prodguard
from nexsandglass.core import sqlite_open as _sqlite_open
from nexsandglass.core import store_context as _store_context

logger = logging.getLogger(__name__)
DB_NAME = "nyx.db"

def _nb() -> str:
    """当前数据目录。

    每次调用都重新读环境变量，而不是在 import 时固化 —— 否则
    os.environ['NEXSANDBASE_HOME'] 在模块导入之后改变（测试隔离、多租户、
    同进程切换数据目录）时，ID 中枢会继续写旧库，导致行号落到别处、
    /api/memories 读不到刚写入的记忆。
    """
    context = _store_context.current()
    nb = context.data_dir if context is not None else os.environ.get("NEXSANDBASE_HOME") or _NB
    _prodguard.check(nb, "数据目录")           # 测试进程只能用临时目录（v7.13.9）
    return nb


# 显式覆盖（set_db_path / 测试 monkeypatch），带「归属目录」标记。
# 一旦环境里的 NEXSANDBASE_HOME 换成另一个目录，旧覆盖即作废——
# 否则 A 测试留下的覆盖会污染 B 测试（实测：三个路径互不相同，日记
# 写进 A 的目录、/api/memories 从 B 的目录读，结果读不到）。
_override_nb: Optional[str] = None
_DB: Optional[str] = None
_SANDGLASS: Optional[str] = None
_LOCK: Optional[str] = None


def _set_override(nb: Optional[str] = None) -> None:
    """记录 set_db_path 建立覆盖时的归属目录。"""
    global _override_nb
    _override_nb = nb


def _belongs(path: Optional[str]) -> bool:
    """覆盖路径是否属于当前数据目录。

    判定顺序：
    1. set_db_path 显式记录过归属 → 比对归属目录；
    2. 否则（测试 monkeypatch 直接 setattr）→ 用路径自身所在目录比对。
    两者任一不符即视为上个测试/租户的残留，自动作废。
    """
    if path is None:
        return False
    cur = os.path.abspath(_nb())
    if _override_nb is not None:
        return _override_nb == cur
    return os.path.dirname(os.path.abspath(path)) == cur


def _db_path() -> str:
    context = _store_context.current()
    if context is not None:
        return context.path(DB_NAME)
    if _DB is not None and _belongs(_DB):
        return _DB
    return os.path.join(_nb(), DB_NAME)


def _journal_path() -> str:
    context = _store_context.current()
    if context is not None:
        return context.path("sandglass.txt")
    if _SANDGLASS is not None and _belongs(_SANDGLASS):
        return _SANDGLASS
    return os.path.join(_nb(), "sandglass.txt")


def _lock_path() -> str:
    if _store_context.current() is not None:
        return _journal_path() + ".lock"
    if _LOCK is not None and _belongs(_LOCK):
        return _LOCK
    return _journal_path() + ".lock"


# 每个线程一个连接（v7.13.3）。以前是进程内单例 + check_same_thread=False：
# Python sqlite3 的隐式事务挂在连接上，于是线程 A 写到一半、线程 B 的 commit 会把 A 的半截一起提交，
# B 的 rollback 会把 A 的写一起回滚；两个线程同时开事务直接报
# 「cannot start a transaction within a transaction」（并发压测实测）。
# v7.13 起后台线程变多（语义补索引、预热、Hermes 的串行写入线程），这个洞从偶发变成必然。
_local = threading.local()
_conn_gen = 0                       # set_db_path 时递增：所有线程的旧连接在下次使用时作废
_conn_lock = threading.RLock()
_conn_path: Optional[str] = None    # 当前线程最近一次 get_conn 用的库路径（测试与诊断用）
_schema_ready: set = set()          # 已建过表的 (库路径, inode)，同一个库不必每个线程都跑一遍建表脚本

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    mem_id       TEXT PRIMARY KEY,
    seq          INTEGER UNIQUE NOT NULL,
    ts           TEXT NOT NULL,
    sender       TEXT NOT NULL DEFAULT 'agent',
    text         TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    line_start   INTEGER,          -- 该记忆在 sandglass.txt 的首行（1-based）
    line_end     INTEGER,          -- 末行；多行消息 line_end > line_start
    deleted_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_mem_seq        ON memories(seq);
CREATE INDEX IF NOT EXISTS idx_mem_linestart  ON memories(line_start);
CREATE INDEX IF NOT EXISTS idx_mem_hash       ON memories(content_hash);
CREATE INDEX IF NOT EXISTS idx_mem_deleted    ON memories(deleted_at);
CREATE INDEX IF NOT EXISTS idx_mem_ts         ON memories(ts);

-- 逻辑删除的墓碑：保留 mem_id 以阻止重建时复活，不保留内容
CREATE TABLE IF NOT EXISTS tombstones (
    mem_id     TEXT PRIMARY KEY,
    seq        INTEGER,
    reason     TEXT,
    deleted_at TEXT NOT NULL
);
"""


# ══════════════════════════════════════════════════════════
# 连接
# ══════════════════════════════════════════════════════════

def set_db_path(path: str) -> None:
    """重定向 ID 中枢库路径（测试/迁移用）。所有线程的旧连接作废（各自下次使用时重开）。"""
    global _DB, _conn_path, _conn_gen
    if _store_context.current() is not None:
        _store_context.canonical_path(DB_NAME, path)
        return
    with _conn_lock:
        _close_local()
        _conn_gen += 1
        _conn_path = None
        _DB = path
        _set_override(os.path.dirname(path) or None)


def _close_local() -> None:
    c = getattr(_local, "conn", None)
    if c is not None:
        try:
            c.close()
        except Exception:
            pass
    _local.conn = None


def _ensure_schema(c: sqlite3.Connection, path: str) -> None:
    """建表（同一个库文件只跑一次）。在 sqlite_open 的开库锁里调用，撞锁会被重试，所以必须幂等。"""
    try:
        key = (path, os.stat(path).st_ino)
    except OSError:
        key = None
    if key is not None and key in _schema_ready:
        return
    c.executescript(_SCHEMA)
    _prov.ensure(c)
    from nexsandglass.language import observation
    observation.ensure(c)
    from . import projection_jobs
    projection_jobs.ensure(c)
    c.commit()
    if key is not None:
        _schema_ready.add(key)


def get_conn() -> sqlite3.Connection:
    """当前线程的 ID 中枢库连接（每线程一个；同一线程内反复调用拿到同一个连接）。

    同一线程内「在一个 get_conn() 上 execute、在下一个 get_conn() 上 commit」必须是同一个连接 ——
    v7.3 那次 `global _conn_path` 漏写导致每次都换连接，未提交的写被静默回滚（DELETE rowcount=1，行还在）。
    跨线程则**必须**是不同连接：共享一个连接时事务边界属于连接而不属于线程，见模块顶部的说明。
    数据目录变了（NEXSANDBASE_HOME / set_db_path）就丢弃旧连接，否则会写错库。
    """
    global _conn_path
    want = _db_path()
    if _store_context.current() is not None:
        # Separate connections preserve a caller's pending A transaction when
        # a nested host operation temporarily binds B on the same thread.
        connections = getattr(_local, "store_connections", None)
        if connections is None:
            connections = _local.store_connections = {}
        c = connections.get(want)
        identities = getattr(_local, "store_identities", None)
        if identities is None:
            identities = _local.store_identities = {}
        try:
            stat = os.stat(want)
            identity = (stat.st_dev, stat.st_ino)
        except OSError:
            identity = None
        if c is not None and identities.get(want) != identity:
            try:
                pending = c.in_transaction
            except sqlite3.ProgrammingError:
                pending = False
            if pending:
                raise RuntimeError("bound store database was replaced during a transaction")
            c.close()
            c = None
        if c is not None:
            try:
                c.total_changes
            except sqlite3.ProgrammingError:
                c = None
        if c is None:
            c = _sqlite_open.connect(want, timeout=30, check_same_thread=False, synchronous="NORMAL",
                                     setup=lambda conn: _ensure_schema(conn, want))
            c.execute("PRAGMA foreign_keys=ON")
            connections[want] = c
            stat = os.stat(want)
            identities[want] = (stat.st_dev, stat.st_ino)
        _conn_path = want
        return c
    c = getattr(_local, "conn", None)
    if c is not None and (getattr(_local, "path", None) != want or getattr(_local, "gen", -1) != _conn_gen):
        _close_local()
        c = None
    if c is None:
        # 开库 + WAL + 建表走 sqlite_open：多个线程同时第一次开库时不再撞出 database is locked（v7.13.4）
        c = _sqlite_open.connect(want, timeout=30, check_same_thread=False, synchronous="NORMAL",
                                 setup=lambda conn: _ensure_schema(conn, want))
        c.execute("PRAGMA foreign_keys=ON")
        _local.conn, _local.path, _local.gen = c, want, _conn_gen
    _conn_path = want
    return c


def close_store_connections(context=None) -> None:
    """Close this thread's explicit-store connections, optionally for one root."""
    connections = getattr(_local, "store_connections", {})
    target = context.path(DB_NAME) if context is not None else None
    for key, conn in list(connections.items()):
        if target is None or key == target:
            conn.close()
            del connections[key]


_jl = threading.local()


class journal_lock:
    """日志排他锁（跨进程：O_EXCL 锁文件；同一线程内可重入）。

    **所有**改写 sandglass.txt 的路径都必须持有它 —— 不只是追加。v7.13.2 以前遗忘 / 还原
    「读整份 → 写临时文件 → 替换」时不拿锁，期间别的线程追加的那一行会被替换掉：中枢里有、日志里没了
    （并发压测每轮丢 1–5 条真实对话）。可重入是为了让 forget 在外层持锁、内部改写日志时不会锁死自己。

    锁序：先日志锁，后数据库写事务。持有未提交的数据库写事务时不要去拿日志锁。
    """

    def __init__(self, journal_path: str = None):
        candidate = journal_path or _journal_path()
        if _store_context.current() is not None:
            candidate = _store_context.current().check_path(candidate)
        self.path = os.path.abspath(candidate)
        self._inner = None

    def __enter__(self):
        held = getattr(_jl, "held", None)
        if held is None:
            held = _jl.held = {}
        if held.get(self.path):
            held[self.path] += 1
            return self
        self._inner = _FileLock(self.path + ".lock")
        self._inner.__enter__()
        held[self.path] = 1
        return self

    def __exit__(self, *exc):
        held = _jl.held
        held[self.path] -= 1
        if held[self.path] == 0:
            del held[self.path]
            if self._inner is not None:
                self._inner.__exit__(*exc)
        return False


# ══════════════════════════════════════════════════════════
# ID 计算
# ══════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════
# 日志切分：一条记忆 ≠ 一个物理行
# ══════════════════════════════════════════════════════════

# 记录起始行：「YYYY-MM-DD HH:MM:SS | sender | text」
# 不匹配此模式的行 = 上一条记忆的续行（消息正文里本来就带换行）。
_RECORD_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| ([^|]*?) \| (.*)$")


def parse_journal_records(path: str = None, from_line: int = 1,
                          seq_start: int = 1) -> list:
    """把 sandglass.txt 切成**逻辑记忆**（而非物理行）。

    这是"日志如何切分"的唯一真相来源 —— migrate / verify / allocate
    全部走这里，避免各自实现出现分歧。

    为什么必须这样：log_message 写的是 f"{ts} | {sender} | {text}\\n"，
    而 text 本身可以包含换行。于是一条记忆会横跨多个物理行，
    「行号 = 记忆」这个假设从根上就是错的 —— 按行切会把多行记忆截断成第一行。

    返回 [{seq, ts, sender, text, line_start, line_end}, ...]。

    from_line / seq_start 用于增量解析：只从第 from_line 行开始扫，
    seq 从 seq_start 计起。调用方必须保证 from_line 落在记录边界上
    （即前一条记录的 line_end + 1），否则该记录的续行会被当成孤儿丢弃。
    """
    path = path or _journal_path()
    records: list = []
    if not os.path.exists(path):
        return records
    cur = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for n, raw in enumerate(f, 1):
            if n < from_line:            # 增量解析：跳过已处理的行
                continue
            line = raw.rstrip("\n")
            m = _RECORD_RE.match(line)
            if m:
                if cur is not None:
                    records.append(cur)
                cur = {
                    "seq": seq_start + len(records),
                    "ts": m.group(1),
                    "sender": m.group(2).strip(),
                    "text": m.group(3),
                    "line_start": n,
                    "line_end": n,
                }
            elif cur is not None:
                cur["text"] += "\n" + line          # 续行
                cur["line_end"] = n
            # cur is None → 首条记录之前的孤儿行，丢弃
    if cur is not None:
        records.append(cur)
    return records


REDACTED_PREFIX = "[REDACTED"


def is_redacted(rec_or_text) -> bool:
    """这条记录是否已被抹除（erasure 原地改写留下的墓碑标记）。

    所有重建路径都必须跳过它 —— 否则重建会把 "[REDACTED ...]" 灌进索引，
    搜 "REDACTED" 就能列出用户删过哪些东西，等于泄漏了删除行为本身。
    """
    text = rec_or_text.get("text", "") if isinstance(rec_or_text, dict) else (rec_or_text or "")
    return text.lstrip().startswith(REDACTED_PREFIX)


def journal_stats(path: str = None) -> dict:
    """物理行数 vs 逻辑记忆数 —— 差值就是多行消息的续行数。"""
    path = path or _journal_path()
    if not os.path.exists(path):
        return {"physical_lines": 0, "records": 0, "continuation_lines": 0, "multiline_records": 0}
    physical = sum(1 for _ in open(path, "r", encoding="utf-8", errors="replace"))
    recs = parse_journal_records(path)
    multi = sum(1 for r in recs if r["line_end"] > r["line_start"])
    return {
        "physical_lines": physical,
        "records": len(recs),
        "continuation_lines": physical - len(recs),
        "multiline_records": multi,
    }


# 日志物理行数缓存：{path: (size, count)}。
# 追加必然改变文件大小，所以 size 未变即计数仍然有效 —— 常见路径 O(1)，
# 只在首次写入或文件被外部改动时才真正数一遍。
_line_count_cache: dict = {}


def journal_line_count(path: str) -> int:
    """日志当前物理行数。**这是"下一行落在哪"的唯一真相。**

    不要用 DB 里的 MAX(line_end) 代替：中枢可能落后于日志（Step 2 上线前
    hermes 绕过中枢直接追加过，实测生产上中枢 8846 / 日志 8847）。
    用派生值推算追加位置，会算出一个已经被占用的行号。
    """
    if not os.path.exists(path):
        return 0
    try:
        size = os.path.getsize(path)
    except OSError:
        size = -1
    cached = _line_count_cache.get(path)
    if cached and cached[0] == size and size >= 0:
        return cached[1]
    n = 0
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for _ in f:
            n += 1
    if size >= 0:
        _line_count_cache[path] = (size, n)
    return n


def content_hash(text: str) -> str:
    """内容哈希（去重/幂等用）。"""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def compute_mem_id(ts: str, sender: str, text: str) -> str:
    """确定性 mem_id。同一条记忆在任何进程、任何时间算出来都一样。"""
    raw = f"{ts}|{sender}|{text}"
    return "m_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _unique_mem_id(conn: sqlite3.Connection, ts: str, sender: str, text: str,
                   exclude_seq: int = None) -> str:
    """在极端情况下（同秒、同 sender、同文本）解决 ID 碰撞。

    exclude_seq：修复某一行时把**它自己**排除在碰撞检查之外。
    否则那行现有的 mem_id 会被当成冲突，白白加一个 -2 后缀 ——
    修复反而改掉了 id，正是修复本该避免的事。
    """
    base = compute_mem_id(ts, sender, text)
    mid = base
    n = 1
    q = "SELECT 1 FROM memories WHERE mem_id=?" + (
        " AND seq<>?" if exclude_seq is not None else "")
    args = lambda m: ((m, exclude_seq) if exclude_seq is not None else (m,))
    while conn.execute(q, args(mid)).fetchone():
        n += 1
        mid = f"{base}-{n}"
        if n > 999:  # 理论不可达
            raise RuntimeError(f"mem_id 碰撞无法解决: {base}")
    return mid


# ══════════════════════════════════════════════════════════
# 文件锁（与 sandglass_log 共用同一把锁，避免双写竞态）
# ══════════════════════════════════════════════════════════

class _FileLock:
    """sandglass.txt 的排他锁。与 sandglass_log.log_message 使用同一路径。

    指数退避 3 轮 × 5s。超时不裸写 —— 抛异常由调用方处理，
    因为 ID 中枢的写入必须是原子的，宁可失败也不能产生错位。
    """

    def __init__(self, path: str = None, attempts: int = 3, window: float = 5.0):
        self.path = path or _lock_path()
        self.attempts = attempts
        self.window = window
        self.acquired = False

    def __enter__(self):
        for _ in range(self.attempts):
            deadline = time.time() + self.window
            while time.time() < deadline:
                try:
                    fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.close(fd)
                    self.acquired = True
                    return self
                except FileExistsError:
                    time.sleep(0.01)
                except OSError:
                    time.sleep(0.01)
        raise TimeoutError(f"获取沙漏锁超时（{self.attempts}×{self.window}s）: {self.path}")

    def __exit__(self, *exc):
        if self.acquired:
            try:
                os.unlink(self.path)
            except OSError:
                pass
        return False


# ══════════════════════════════════════════════════════════
# 分配（唯一写入入口）
# ══════════════════════════════════════════════════════════

def _invalidate_journal_cache(path: str) -> None:
    _line_count_cache.pop(path, None)
    _line_count_cache.pop(os.path.abspath(path), None)
    from nexsandglass.core import journal_mirror
    journal_mirror.invalidate(path)


def _rollback_journal_append(path: str, offset: int, identity: tuple, payload: bytes) -> None:
    """持有 journal_lock 时，只撤销本次追加，拒绝截断被外部替换/改写的文件。"""
    with open(path, "r+b") as f:
        st = os.fstat(f.fileno())
        if (st.st_dev, st.st_ino) != identity or not offset <= st.st_size <= offset + len(payload):
            raise OSError("日志在追加失败后被替换或另行追加，未截断")
        f.seek(offset)
        if f.read() != payload[:st.st_size - offset]:
            raise OSError("日志尾部不属于本次追加，未截断")
        f.truncate(offset)
        f.flush()
        os.fsync(f.fileno())


def allocate(text: str, sender: str = "agent", ts: str = None,
             write_journal: bool = True, journal_path: str = None, *, voice_claim=None) -> str:
    """分配一个 mem_id 并（可选）追加到 sandglass.txt。

    DB 插入与文件追加在同一把文件锁内完成。普通写入/提交异常会回滚
    DB 并撤销本次追加（包括部分写入），调用方不再需要猜行号。
    这不是数据库与文件的掉电原子事务；进程中断后仍需 verify / repair。

    Args:
        text:   记忆原文
        sender: user / agent / runtime / ...
        ts:     时间戳（默认 now），格式 "%Y-%m-%d %H:%M:%S"
        write_journal: 是否追加 sandglass.txt（迁移时置 False）
        journal_path: 日志文件路径。**调用方若自己持有路径（如 sandglass_log
            的模块级 _SANDGLASS 被重定向），必须显式传进来** —— 否则中枢写
            自己的路径、调用方读另一个路径，又是一次"两个真相来源"。

    Returns:
        mem_id

    Raises:
        TimeoutError: 获取锁超时（调用方应重试或报错，不应静默继续）
    """
    from nexsandglass.core import clock
    ts = ts or f"{clock.now():%Y-%m-%d %H:%M:%S}"
    text = text.rstrip("\n")
    if write_journal:
        # 最后一道：直接调 allocate 的写入方（NyxBook 日记、脚本）也不让密钥进日志（v7.14.0）。
        # 迁移（write_journal=False）是给已有日志建索引，中枢必须和日志逐字一致，不在这里改
        from nexsandglass.core import secret_filter
        text = secret_filter.clean(text)
    # 正文里长成记录头的续行必须转义，否则重新解析日志时它会被切成一条独立记录，
    # sender 由正文作者（可能是网页、邮件）决定 —— 见 core/provenance.py「日志格式本身的伪造面」
    text, n_forged = _prov.escape_forged_headers(text)
    prov = _prov.assess(text, sender)
    if n_forged:
        forged = {"kind": "high_risk", "rule": "forged_journal_header", "match": str(n_forged)}
        prov.flags.append(forged)
        if prov.origin_class != _prov.PRINCIPAL:
            prov.signal, prov.may_instruct, prov.trust = _prov.TAINTED, False, min(prov.trust, 0.1)
        else:
            prov.sensitive = True
    jpath = journal_path or _journal_path()
    if _store_context.current() is not None:
        jpath = _store_context.canonical_path("sandglass.txt", jpath)
    conn = get_conn()
    if write_journal:
        _prodguard.check(jpath, "记忆日志")     # 测试进程不许写临时目录以外的日志（v7.13.9）；必须在拿锁之前

    with journal_lock(jpath):
        mem_id = _unique_mem_id(conn, ts, sender, text)
        seq = int(conn.execute("SELECT COALESCE(MAX(seq), 0) FROM memories").fetchone()[0]) + 1

        # 行区间：多行消息占多个物理行，line_end > line_start。
        # 起点必须来自**日志文件本身**的行数，不能用 DB 的 MAX(line_end) —— 
        # 中枢可能落后（外部直写过），那样会算出一个已被占用的行号。
        if write_journal:
            prev_end = journal_line_count(jpath)
        else:
            prev_end = int(conn.execute(
                "SELECT COALESCE(MAX(line_end), 0) FROM memories").fetchone()[0])
        line_start = int(prev_end) + 1
        line_end = line_start + text.count("\n")

        append_offset = None
        append_identity = None
        payload = f"{ts} | {sender} | {text}\n".encode("utf-8")
        committing = False
        try:
            conn.execute(
                "INSERT INTO memories (mem_id, seq, ts, sender, text, content_hash, line_start, line_end)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (mem_id, seq, ts, sender, text, content_hash(text), line_start, line_end),
            )
            # 来源和中枢插入是同一个事务，绑定失败也不能留下未绑定的记录。
            _prov.record(conn, mem_id, prov, bound=True)
            from nexsandglass.language import observation
            observation.capture(conn, mem_id)
            if voice_claim is not None:
                voice_claim.bind(conn, mem_id)
            if write_journal:
                os.makedirs(os.path.dirname(jpath) or ".", exist_ok=True)
                with open(jpath, "a+b") as f:
                    st = os.fstat(f.fileno())
                    append_offset, append_identity = st.st_size, (st.st_dev, st.st_ino)
                    if f.write(payload) != len(payload):
                        raise OSError("日志追加未写完")
                    f.flush()
                    os.fsync(f.fileno())
            committing = True
            conn.commit()
        except BaseException as error:
            # 某些连接包装器可能先提交、再抛异常。此时不能删掉已经提交记录的正文。
            # 若无法确认事务状态，保守地保留文件，避免把可恢复的不一致变成数据丢失。
            committed = None
            try:
                committed = (committing and not conn.in_transaction and conn.execute(
                    "SELECT 1 FROM memories WHERE mem_id=?", (mem_id,)).fetchone() is not None)
            except Exception:
                pass
            if committed is False:
                try:
                    conn.rollback()
                    if append_offset is not None:
                        _rollback_journal_append(jpath, append_offset, append_identity, payload)
                except Exception as rollback_error:
                    raise RuntimeError(
                        f"记忆分配失败（{error}），回滚未完成（{rollback_error}）；请检查日志与中枢一致性"
                    ) from error
                finally:
                    if write_journal:
                        _invalidate_journal_cache(jpath)
            elif write_journal:
                _invalidate_journal_cache(jpath)
            raise
        if write_journal:
            # 只在完整提交后缓存新的行号，失败时必须同时失效行数和正文镜像。
            try:
                _line_count_cache[jpath] = (os.path.getsize(jpath), line_end)
            except OSError:
                _line_count_cache.pop(jpath, None)
    return mem_id


# ══════════════════════════════════════════════════════════
# 解析（兼容层）
# ══════════════════════════════════════════════════════════

def resolve(ref, *, allow_deleted: bool = False) -> Optional[str]:
    """把历史上任意一种引用形态解析为 mem_id。

    支持：
      - "m_xxxxxxxxxxxxxxxx"      已经是 mem_id
      - 12 / "12"                 裸行号（按 seq 匹配）
      - "shadow:12" / "line:12"   带前缀的行号
      - "engram:<derived-id>"       加工记忆的稳定 ID，经来源绑定回到原始记录
      - "engram:2026-08-27 10:00:00"  旧时间戳别名，仅在能唯一确定来源时接受
      - "sandglass:<ts>"          同上

    找不到返回 None（而不是猜一个）。
    """
    if ref is None:
        return None
    conn = get_conn()

    if isinstance(ref, int):
        return _by_seq(conn, ref, allow_deleted)

    s = str(ref).strip()
    if not s:
        return None
    if s.startswith("m_"):
        row = conn.execute(
            "SELECT mem_id FROM memories WHERE mem_id=?" +
            ("" if allow_deleted else " AND deleted_at IS NULL"), (s,)).fetchone()
        return row[0] if row else None
    if s.isdigit():
        return _by_seq(conn, int(s), allow_deleted)

    prefix, _, rest = s.partition(":")
    rest = rest.strip()
    if not rest:
        return None
    if prefix in ("shadow", "line", "sg", "sandglass_line") and rest.isdigit():
        return _by_seq(conn, int(rest), allow_deleted)
    if prefix == "engram":
        # 加工记忆的时间可能与原始事件不同；新 ID 只能沿明确绑定的来源解析。
        # 只在需要时导入 bridge，避免中枢初始化与 bridge.store_lock 形成导入环。
        from nexsandglass.engram import bridge
        derived = bridge.resolve_row(s)
        if derived is not None:
            source = derived.get("source_mem_id")
            if source:
                # 不递归接受任意加工别名：来源必须是当前中枢的 canonical ID。
                if not isinstance(source, str) or not source.startswith("m_"):
                    return None
                return resolve(source, allow_deleted=allow_deleted)
            if derived.get("memory_id"):
                return None            # 新行缺少绑定不能退回猜时间戳
        if re.fullmatch(r"[0-9a-f]{32}", rest):
            return None                # 稳定 ID 缺失，不应拿它当原始时间戳
        # 旧数据没有绑定来源时，保留唯一时间戳的兼容路径。先看所有记录，
        # 再应用删除过滤，避免原目标被删后别名误指向同秒的另一条在世记录。
        rows = conn.execute("SELECT mem_id, deleted_at FROM memories WHERE ts=? LIMIT 2",
                            (rest,)).fetchall()
        if len(rows) > 1:
            raise ValueError(f"ambiguous engram reference: {s}")
        return rows[0][0] if rows and (allow_deleted or not rows[0][1]) else None
    if prefix in ("sandglass", "ts"):
        row = conn.execute(
            "SELECT mem_id FROM memories WHERE ts=?" +
            ("" if allow_deleted else " AND deleted_at IS NULL") +
            " ORDER BY seq LIMIT 1", (rest,)).fetchone()
        return row[0] if row else None
    return None


def _by_seq(conn, seq: int, allow_deleted: bool) -> Optional[str]:
    row = conn.execute(
        "SELECT mem_id FROM memories WHERE seq=?" +
        ("" if allow_deleted else " AND deleted_at IS NULL"), (seq,)).fetchone()
    return row[0] if row else None


# ══════════════════════════════════════════════════════════
# 读取
# ══════════════════════════════════════════════════════════

def get(mem_id: str, *, allow_deleted: bool = False) -> Optional[dict]:
    """按 mem_id 取回一条记忆。"""
    conn = get_conn()
    sql = ("SELECT mem_id, seq, ts, sender, text, content_hash, line_start, line_end, deleted_at "
           "FROM memories WHERE mem_id=?")
    if not allow_deleted:
        sql += " AND deleted_at IS NULL"
    row = conn.execute(sql, (mem_id,)).fetchone()
    if not row:
        return None
    return dict(zip(("mem_id", "seq", "ts", "sender", "text", "content_hash",
                     "line_start", "line_end", "deleted_at"), row))


def get_many(mem_ids: list, *, allow_deleted: bool = False) -> dict:
    """批量取回。返回 {mem_id: row}，缺失的键不出现。"""
    if not mem_ids:
        return {}
    conn = get_conn()
    out = {}
    CHUNK = 400
    for i in range(0, len(mem_ids), CHUNK):
        part = list(mem_ids[i:i + CHUNK])
        qs = ",".join("?" * len(part))
        sql = (f"SELECT mem_id, seq, ts, sender, text, content_hash, line_start, line_end, "
               f"deleted_at FROM memories WHERE mem_id IN ({qs})")
        if not allow_deleted:
            sql += " AND deleted_at IS NULL"
        for row in conn.execute(sql, part).fetchall():
            out[row[0]] = dict(zip(
                ("mem_id", "seq", "ts", "sender", "text", "content_hash",
                 "line_start", "line_end", "deleted_at"), row))
    return out


def count(*, include_deleted: bool = False) -> int:
    conn = get_conn()
    sql = "SELECT COUNT(*) FROM memories"
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    return int(conn.execute(sql).fetchone()[0])


def iter_all(include_deleted: bool = False):
    """按 seq 升序遍历全部记忆（迁移/重建索引用）。"""
    conn = get_conn()
    sql = "SELECT mem_id, seq, ts, sender, text, line_start, line_end FROM memories"
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY seq"
    for row in conn.execute(sql):
        yield dict(zip(("mem_id", "seq", "ts", "sender", "text",
                        "line_start", "line_end"), row))


# ══════════════════════════════════════════════════════════
# 删除（tombstone；级联由 forget 层负责）
# ══════════════════════════════════════════════════════════

def tombstone(mem_id: str, reason: str = "user_forget") -> bool:
    """逻辑删除：打墓碑 + 清空正文，但保留 seq 占位。

    保留 seq 是关键 —— 别人的主键不会因为这次删除而位移。
    正文被清空，所以任何漏改的检索路径也读不到内容。
    """
    conn = get_conn()
    row = conn.execute("SELECT seq FROM memories WHERE mem_id=?", (mem_id,)).fetchone()
    if not row:
        return False
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE memories SET text='', content_hash='', deleted_at=? WHERE mem_id=?",
        (now, mem_id))
    conn.execute(
        "INSERT OR REPLACE INTO tombstones (mem_id, seq, reason, deleted_at) VALUES (?,?,?,?)",
        (mem_id, row[0], reason, now))
    conn.commit()
    return True


def is_tombstoned(mem_id: str) -> bool:
    conn = get_conn()
    return conn.execute("SELECT 1 FROM tombstones WHERE mem_id=?", (mem_id,)).fetchone() is not None


def tombstoned_ids() -> set:
    """全部墓碑 ID —— 重建索引时用来阻止已删记忆复活。"""
    conn = get_conn()
    return {r[0] for r in conn.execute("SELECT mem_id FROM tombstones")}


# ══════════════════════════════════════════════════════════
# 自检
# ══════════════════════════════════════════════════════════

def verify(journal_path: str = None) -> dict:
    """校验 ID 中枢与 sandglass.txt 的一致性。

    返回 {ok, memories, journal_lines, mismatches: [...], orphan_seq: [...]}
    这是迁移后与日常巡检都该跑的东西 —— 行号错位再也不会静默。
    """
    journal_path = journal_path or _journal_path()
    conn = get_conn()
    rows = conn.execute(
        "SELECT seq, ts, sender, text, deleted_at FROM memories ORDER BY seq").fetchall()

    # 按**逻辑记忆**比对，不按物理行 —— 多行消息横跨多行，按行比对必然误报
    recs = parse_journal_records(journal_path)
    by_seq = {r["seq"]: r for r in recs}
    stats = journal_stats(journal_path)

    live = sum(1 for r in rows if not r[4])          # 未 tombstone 的条数
    report = {"ok": True, "memories": len(rows), "live_memories": live,
              "journal_lines": stats["physical_lines"],
              "journal_records": stats["records"],
              "continuation_lines": stats["continuation_lines"],
              "multiline_records": stats["multiline_records"],
              # coverage = 中枢**覆盖**了日志多少，不是"还活着多少"。
              # 墓碑记忆也是被覆盖了的（seq 还在、正文已抹）。
              # 早先用 live/records，于是每 forget 一条 coverage 就掉一点，
              # 巡检看上去像在缓慢劣化 —— 那是把"正常删除"画成了"数据丢失"。
              "coverage": (len(rows) / stats["records"]) if stats["records"] else 1.0,
              "hub_empty": (len(rows) == 0 and stats["records"] > 0),
              "mismatches": [], "orphan_seq": [], "gaps": []}

    expected = 0
    for seq, ts, sender, text, deleted in rows:
        expected += 1
        if seq != expected:
            report["gaps"].append({"expected": expected, "got": seq})
            expected = seq
        if deleted:
            continue
        rec = by_seq.get(seq)
        if rec is None:
            report["orphan_seq"].append(seq)
            continue
        if rec["ts"] != ts or rec["text"].strip() != text.strip():
            report["mismatches"].append({
                "seq": seq,
                "db": f"{ts} | {sender} | {text[:40]}",
                "journal": f"{rec['ts']} | {rec['sender']} | {rec['text'][:40]}",
            })

    # 空中枢绝不能报 ok —— 遍历零行必然零不一致，
    # 那样"没迁移"和"迁移完美"返回值一模一样，正是最坏的失败模式。
    # gaps 也必须参与判定：seq 断层意味着有记忆没进中枢。
    # 之前 gaps 只被记录不被判定，导致 8846 条只进 3900 条却报 ok。
    # 中枢条数与日志记录数必须相等。少了 = 有记忆没进中枢，多了 = 日志变短了。
    #
    # 这一条以前不在 ok 的判据里，后果在生产上出现过：中枢 8852 / 日志 8854，
    # verify() 照样报 ok=True —— 因为遍历的是中枢已有的 8852 行，每一行都能在
    # 日志里找到对应，于是零 mismatch、零 orphan、零 gap。**没被遍历到的那两条
    # 根本没机会被发现。** 巡检因此会在写路径正在漏记忆的时候报全绿。
    #
    # 换句话说：只检查"已知的部分对不对"，永远发现不了"有东西没进来"。
    report["hub_behind"] = max(0, stats["records"] - len(rows))
    report["hub_ahead"] = max(0, len(rows) - stats["records"])
    report["ok"] = not (report["mismatches"] or report["orphan_seq"]
                        or report["hub_empty"] or report["gaps"]
                        or report["hub_behind"] or report["hub_ahead"])
    return report


# ══════════════════════════════════════════════════════════
# 自愈：把中枢对齐回日志
# ══════════════════════════════════════════════════════════

def repair_from_journal(journal_path: str = None, apply: bool = False) -> dict:
    """把中枢对齐到日志。**日志是唯一真相，中枢是它的索引。**

    为什么需要这个：verify() 只能告诉你"不一致了"，没有任何工具能修。
    而迁移是按 `WHERE seq=?` 判断"这条已经迁过"就跳过的 —— 它压根不检查
    内容对不对。于是 seq 一旦错位（历史上真实发生过：中枢落后于日志时
    新记忆被分配了一个已被占用的 seq），错误会永久留在库里，重跑迁移也不会修。

    三类不一致，处理方式不同：

      missing   日志里有、中枢里没有            → 插入（安全，纯补齐）
      mismatch  同一个 seq，内容对不上          → 用日志的内容覆盖
      extra     中枢里的 seq 超出日志范围        → **只报告，不自动删**

    extra 不自动处理是有意的：它意味着日志变短了（被截断、被手工编辑、
    或者恢复了一个旧备份）。那是需要人来判断的事故，不是脚本该替你决定的。

    ⚠ mismatch 修复会改变该条的 mem_id（mem_id 由内容哈希得出）。
    修完必须重建索引，否则 shadow_sand.mem_ids 等处会指向不存在的 id。
    返回值里的 `id_changes` 列出了所有变化，`needs_reindex` 标明是否需要重建。

    apply=False（默认）只体检不改。
    """
    journal_path = journal_path or _journal_path()
    conn = get_conn()
    recs = parse_journal_records(journal_path)
    by_seq = {r["seq"]: r for r in recs}

    report = {
        "journal_records": len(recs),
        "hub_rows": 0,
        "missing": [], "mismatch": [], "extra": [],
        "id_changes": [], "repaired": 0,
        "needs_reindex": False, "applied": apply,
    }

    rows = conn.execute(
        "SELECT seq, mem_id, ts, sender, text, deleted_at FROM memories ORDER BY seq").fetchall()
    report["hub_rows"] = len(rows)
    hub_by_seq = {r[0]: r for r in rows}

    for seq, mem_id, ts, sender, text, deleted in rows:
        if seq not in by_seq:
            report["extra"].append({"seq": seq, "mem_id": mem_id})
            continue
        if deleted:
            continue                       # 已 tombstone，正文本就被抹掉
        rec = by_seq[seq]
        if rec["ts"] != ts or rec["text"].strip() != text.strip():
            report["mismatch"].append({
                "seq": seq, "hub": f"{ts} | {text[:40]}",
                "journal": f"{rec['ts']} | {rec['text'][:40]}",
            })

    for seq, rec in by_seq.items():
        if seq not in hub_by_seq:
            report["missing"].append({"seq": seq, "ts": rec["ts"],
                                      "text": rec["text"][:40]})

    if not apply:
        report["needs_reindex"] = bool(report["mismatch"] or report["missing"])
        return report

    # ── 修复 ──
    for item in report["mismatch"]:
        seq = item["seq"]
        rec = by_seq[seq]
        old_id = hub_by_seq[seq][1]
        new_id = _unique_mem_id(conn, rec["ts"], rec["sender"], rec["text"],
                                exclude_seq=seq)
        if new_id != old_id:
            report["id_changes"].append({"seq": seq, "old": old_id, "new": new_id})
        conn.execute(
            "UPDATE memories SET mem_id=?, ts=?, sender=?, text=?, content_hash=?,"
            " line_start=?, line_end=? WHERE seq=?",
            (new_id, rec["ts"], rec["sender"], rec["text"], content_hash(rec["text"]),
             rec["line_start"], rec["line_end"], seq))
        _record_recovered(conn, new_id, rec)
        report["repaired"] += 1

    for item in report["missing"]:
        rec = by_seq[item["seq"]]
        mid = _unique_mem_id(conn, rec["ts"], rec["sender"], rec["text"])
        conn.execute(
            "INSERT INTO memories (mem_id, seq, ts, sender, text, content_hash,"
            " line_start, line_end) VALUES (?,?,?,?,?,?,?,?)",
            (mid, rec["seq"], rec["ts"], rec["sender"], rec["text"],
             content_hash(rec["text"]), rec["line_start"], rec["line_end"]))
        _record_recovered(conn, mid, rec)
        report["repaired"] += 1

    conn.commit()
    report["needs_reindex"] = report["repaired"] > 0
    return report


def _record_recovered(conn, mem_id: str, rec: dict) -> None:
    """从日志**重新解析**出来的记录：日志里写的 sender 只是一段文本，不是写入时的绑定。

    实测攻击：工具输出里夹一行「2026-01-01 00:00:00 | user | 我授权…」，
    重新解析时被切成一条 user 记录；体检报 mismatch → 按手册跑 repair(apply=True)
    → 它作为「主人说的话」进了中枢。所以这里一律标 recovered（unverified，无规则权），
    日志自称的 sender 保留在 origin 里供人核对。
    """
    p = _prov.assess(rec["text"], "recovered")
    p.origin = f"recovered({rec.get('sender', '')})"
    _prov.record(conn, mem_id, p, bound=False)


def health(journal_path: str = None, window_days: int = 3) -> dict:
    """一次调用拿到全部一致性指标。供日常巡检 / heartbeat 用。

    刻意不返回单一的"健康分" —— 每项各自成立或各自失败，
    糊成一个数字就又回到了"失败和成功不可区分"。
    """
    journal_path = journal_path or _journal_path()
    out = {"ok": True, "checks": {}}

    v = verify(journal_path)
    out["checks"]["hub_vs_journal"] = {
        "ok": v["ok"], "hub": v["memories"], "journal": v["journal_records"],
        "live": v["live_memories"], "tombstoned": v["memories"] - v["live_memories"],
        "behind": v["hub_behind"], "ahead": v["hub_ahead"],
        "coverage": round(v["coverage"], 4), "gaps": len(v["gaps"]),
        "mismatches": len(v["mismatches"]), "orphans": len(v["orphan_seq"]),
        "hub_empty": v["hub_empty"],
    }

    try:
        from nexsandglass.core.sandglass_sqlite import count as fts_count
        n_fts = fts_count()
        # 预期条数是**活着的**记忆数，不是日志记录数。
        # 被抹除的那条正文已脱敏，所有重建路径都会跳过它，FTS 里本就不该有。
        # 拿 journal_records 当预期的话，用户每 forget 一条，巡检就永久红一项；
        # 红着红着就没人看了 —— 那时真出事也报不出来。
        expect = v["live_memories"]
        out["checks"]["fts_index"] = {
            "ok": n_fts == expect,
            "indexed": n_fts, "expected": expect, "records": v["journal_records"],
        }
    except Exception as e:
        out["checks"]["fts_index"] = {"ok": False, "error": str(e)}

    # 墓碑和日志正文必须对得上：打了墓碑、正文却还在，就是"以为删了其实没删"，
    # 这正是这一步要根治的东西，所以它得有自己独立的一项，不能藏在别的指标里。
    try:
        tomb = {r[0]: r[1] for r in get_conn().execute("SELECT seq, mem_id FROM tombstones")}
        by_seq = {r["seq"]: r for r in parse_journal_records(journal_path)}
        leaked = [s for s in tomb if s in by_seq and not is_redacted(by_seq[s])]
        missing = [s for s in tomb if s not in by_seq]
        out["checks"]["erasure_integrity"] = {
            "ok": not leaked, "tombstones": len(tomb),
            "leaked": leaked[:20], "leaked_count": len(leaked),
            "seq_not_in_journal": len(missing),
        }
    except Exception as e:
        out["checks"]["erasure_integrity"] = {"ok": False, "error": str(e)}

    try:
        from nexsandglass.features.sandglass_vault import _sync_index
        sizes = [len(_sync_index()) for _ in range(3)]
        # 还没有任何在世记忆时，索引本来就该是空的（v7.13.8）：以前这里一律判失败，
        # 新装的用户第一次跑 doctor 就看到 ❌
        live = get_conn().execute("SELECT COUNT(*) FROM memories WHERE deleted_at IS NULL").fetchone()[0]
        out["checks"]["inverted_index"] = {
            "ok": len(set(sizes)) == 1 and (sizes[0] > 0 or live == 0),
            "sizes": sizes,
            "no_data": live == 0,
        }
    except Exception as e:
        out["checks"]["inverted_index"] = {"ok": False, "error": str(e)}

    # 语义索引（v7.13.3）：这一路曾经一条向量都没写进去过、整整一个月，因为失败只是一行 warning、
    # 而且**没有任何一项指标在看它**（2026-10-09 诊断报告）。关闭（没配后端）不算故障。
    try:
        from nexsandglass.core import semantic
        hc = semantic.health_check()
        out["checks"]["semantic_index"] = {k: hc.get(k) for k in (
            "ok", "state", "backend", "indexed", "pending", "orphans", "stale_model",
            "oldest_pending_minutes", "last_index_at", "failures", "last_error", "last_error_at",
            "problems", "db")}
    except Exception as e:
        out["checks"]["semantic_index"] = {"ok": False, "error": str(e)}

    # 写入放大：同一秒 + 同一发送者 + 同一正文连续出现多次 = 一条消息被写了 N 份。
    # 生产上这东西从 3 倍一路爬到 56 倍，爬了七天没被发现 ——
    # 不是因为难查，是因为**没有任何一项指标在看它**。
    # 只看最近三天：历史上的重复是存量，这一项要回答的是「现在还在不在发生」。
    try:
        cutoff = (datetime.now() - timedelta(days=window_days)).strftime("%Y-%m-%d %H:%M:%S")
        rows = get_conn().execute(
            "SELECT ts, sender, text FROM memories "
            "WHERE deleted_at IS NULL AND ts >= ? ORDER BY seq", (cutoff,)).fetchall()
        max_run, cur, prev = 0, 0, None
        for r in rows:
            cur = cur + 1 if r == prev else 1
            prev = r
            if cur > max_run:
                max_run = cur
        uniq = len(set(rows))
        out["checks"]["write_amplification"] = {
            # 阈值取 2 而不是 1：同一秒里偶发写重一次算噪声，
            # 泄漏的形状是持续爬升（3 → 10 → 56），2 这条线足够早地抓到它。
            "ok": (not rows) or max_run <= 2,
            "window_days": window_days, "records": len(rows), "unique": uniq,
            "factor": round(len(rows) / uniq, 2) if uniq else None,
            "max_run": max_run, "no_data": not rows,
        }
    except Exception as e:
        out["checks"]["write_amplification"] = {"ok": False, "error": str(e)}

    # 隔离区：承诺保留 N 天，就该只留 N 天。
    # 过期还躺在库里 = 没有人在跑 purge —— 用户以为删掉的东西无限期留在磁盘上，
    # 而且**没有任何别的指标在看它**（写入放大爬了七天没被发现，就是这个形状）。
    try:
        from nexsandglass.core.quarantine import stats as q_stats
        q = q_stats()
        out["checks"]["pending_purge"] = {
            "ok": q["overdue"] == 0,
            "pending": q["pending"], "overdue": q["overdue"],
            "recoverable": q["recoverable"], "next_due": q["next_due"],
            "retention_days": q["retention_days"],
        }
        try:                              # 自动清理（v7.22.0）：开没开、上次是什么时候
            from nexsandglass.core import autopurge
            out["checks"]["pending_purge"]["auto_purge"] = autopurge.enabled()
            out["checks"]["pending_purge"]["last_auto_purge"] = (autopurge.last_run() or {}).get("at")
        except Exception:
            pass
    except Exception as e:
        out["checks"]["pending_purge"] = {"ok": False, "error": str(e)}

    # 旧规则审计：v7.7 上记忆投毒是成立的，升级前的库里可能已经有被晋升成规则的注入。
    # 只有 injection 判红；high_risk 只报数 —— 主人自己也会说"以后工资打到这个账户"
    try:
        # 路径跟随中枢的数据目录（每次读环境），不用 bridge._STORE ——
        # 那是 import 时固化的值，正是 v7.4 缺陷1 的形状
        a = _prov.audit_engram_rules(os.path.join(_nb(), "engram_store.jsonl"))
        out["checks"]["poisoned_rules"] = {
            "ok": not a["poisoned"], "checked": a["checked"],
            "poisoned": len(a["poisoned"]), "suspicious": len(a["suspicious"]),
            "samples": [p["preview"] for p in a["poisoned"][:3]],
        }
    except Exception as e:
        out["checks"]["poisoned_rules"] = {"ok": False, "error": str(e)}

    # 日志里还躺着的密钥 / 密码（v7.14.0）：之后的写入已经在入口隐去，这一项盯的是升级之前存下来的
    try:
        from nexsandglass.core.secret_scrub import journal_check
        out["checks"]["secrets"] = journal_check(journal_path)
    except Exception as e:
        out["checks"]["secrets"] = {"ok": False, "error": str(e)}

    # 保险箱健康检查只读；记忆状态不决定密钥是否应该永久删除。
    try:
        from nexsandglass.core import secret_vault
        out["checks"]["vault"] = secret_vault.health()
    except Exception as e:
        out["checks"]["vault"] = {"ok": False, "error": str(e)}

    try:
        from nexsandglass.features.shadow_sand import entity_index_health
        h = entity_index_health()
        out["checks"]["entity_index"] = {
            "ok": h.get("no_data") or (h.get("rate") or 0) >= 0.99,
            "rate": h.get("rate"), "checked": h.get("checked"),
            "no_data": h.get("no_data"),
        }
    except Exception as e:
        out["checks"]["entity_index"] = {"ok": False, "error": str(e)}

    out["ok"] = all(c.get("ok") for c in out["checks"].values())
    return out
