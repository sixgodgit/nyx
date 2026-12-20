"""Conduit final-transcript receipts. Identity is local to the authorized store.

A receipt identifies an immutable saved fragment, not a live ASR revision, a
Hermes session or the text itself. A side can span several adjacent fragments.
Only the opaque key and processing state outlive the evidence after erasure.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import uuid

from . import memid

PROTOCOL = "conduit.voice-archive.v1"
_RECEIPT = re.compile(r"conduit-voice:([A-Za-z0-9][A-Za-z0-9_.:-]{0,127}):(0|[1-9][0-9]{0,5})")
_TABLE = """
CREATE TABLE IF NOT EXISTS voice_archive_receipts (
    receipt TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    batch TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','recorded','complete','filtered')),
    mem_id TEXT
) WITHOUT ROWID
"""


def parse(messages, *, audit=False):
    """Check all metadata before reserving either side. Never trust a body ID."""
    if not isinstance(messages, list) or not 1 <= len(messages) <= 500:
        raise ValueError("invalid voice archive batch")
    call = None
    last = -1
    sides = {"user": [], "assistant": []}
    for item in messages:
        if not isinstance(item, dict) or set(item) - {"role", "platform_message_id", "content"}:
            raise ValueError("invalid voice archive fields")
        receipt = item.get("platform_message_id")
        match = _RECEIPT.fullmatch(receipt) if isinstance(receipt, str) else None
        role = item.get("role")
        if not match or role not in ("user", "assistant"):
            raise ValueError("invalid voice archive receipt")
        index = int(match[2])
        if (call is not None and call != match[1]) or not last < index <= 100_000:
            raise ValueError("mixed or unordered voice archive")
        if not audit and role == "user" and sides["assistant"]:
            raise ValueError("expected one voice exchange")
        call, last = match[1], index
        sides[role].append(hashlib.sha256(receipt.encode("ascii")).hexdigest())
    return sides


@dataclass(frozen=True)
class Claim:
    batch: str
    size: int

    def _transition(self, conn, previous, state, mid=None):
        changed = conn.execute(
            "UPDATE voice_archive_receipts SET state=?, mem_id=COALESCE(?,mem_id) "
            "WHERE batch=? AND state=?", (state, mid, self.batch, previous))
        if changed.rowcount != self.size:
            raise RuntimeError("voice archive reservation changed")

    def bind(self, conn, mid):
        """Called inside the canonical record's own transaction, before append."""
        self._transition(conn, "pending", "recorded", mid)

    def finish(self, *, filtered=False):
        conn = memid.get_conn()
        if conn.in_transaction:
            raise RuntimeError("pending transaction during voice archive")
        with conn:
            if filtered:
                self._transition(conn, "pending", "filtered")
            else:
                self._transition(conn, "recorded", "complete")


def _rows(conn, keys):
    if not keys:
        return {}
    params = ",".join("?" for _ in keys)
    rows = conn.execute(
        f"SELECT r.receipt,r.role,r.state,r.mem_id,m.deleted_at,m.mem_id "
        f"FROM voice_archive_receipts r LEFT JOIN memories m ON m.mem_id=r.mem_id "
        f"WHERE r.receipt IN ({params})", keys)
    return {row[0]: tuple(row[1:]) for row in rows}


def _status(row, role):
    if row is None:
        return "missing"
    saved_role, state, mid, deleted, present = row
    if role != saved_role:
        return "review"
    if state == "filtered":
        return "filtered"
    if mid and deleted is not None:
        return "forgotten"
    if state == "complete" and present:
        return "recorded"
    return "review"


def reserve(sides):
    """Claim new sides atomically, before vault capture or any other side effect.

    A crash leaves a durable reservation. Never replay a possibly committed
    write automatically. An overlapping group cannot safely be split by text.
    """
    conn = memid.get_conn()
    if conn.in_transaction:
        raise RuntimeError("pending transaction during voice archive")
    claims = {}
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(_TABLE)
        conn.execute("CREATE INDEX IF NOT EXISTS voice_archive_batch ON voice_archive_receipts(batch)")
        conn.execute("CREATE INDEX IF NOT EXISTS voice_archive_memory ON voice_archive_receipts(mem_id)")
        for role, keys in sides.items():
            if not keys:
                continue
            rows = _rows(conn, keys)
            if rows:
                if len(rows) != len(keys) or any(_status(row, role) == "review" for row in rows.values()):
                    raise RuntimeError("voice archive requires reconciliation")
                continue
            batch = uuid.uuid4().hex
            conn.executemany("INSERT INTO voice_archive_receipts(receipt,role,batch,state) VALUES(?,?,?,'pending')",
                             [(key, role, batch) for key in keys])
            claims[role] = Claim(batch, len(keys))
    return claims


def has_receipts(conn):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='voice_archive_receipts'"
    ).fetchone() is not None


def reconcile(messages):
    """Count saved fragments without loading or returning transcript text."""
    sides = parse(messages, audit=True)
    conn = memid.get_conn()
    report = dict(recorded=0, filtered=0, forgotten=0, missing=0, review=0)
    rows = _rows(conn, sides["user"] + sides["assistant"]) if has_receipts(conn) else {}
    for role, keys in sides.items():
        for key in keys:
            report[_status(rows.get(key), role)] += 1
    return report
