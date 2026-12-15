"""Service-side custody. One serialized dispatcher per encrypted-file vault."""
from __future__ import annotations

from collections import deque
from contextlib import closing
from dataclasses import dataclass
import hmac
import os
from pathlib import Path
import re
import secrets
import stat
import time

from . import secret_vault as vault, vault_model
from .store_context import StoreContext

HOLD_SECONDS = 7 * 86400
GRANT_SECONDS = 120


class Denied(Exception):
    pass


def require(condition):
    if not condition:
        raise Denied()


def private(path: Path, *, directory=False):
    st = path.lstat()
    require(st.st_uid == os.geteuid() and st.st_mode & 0o077 == 0)
    require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1)


def check_paths(root: Path, key: Path) -> None:
    require(root.is_absolute() and root.resolve() == root and key.is_absolute() and key.resolve() == key)
    private(root, directory=True)
    private(key.parent, directory=True)
    require(not key.is_relative_to(root))
    for path in (root / vault.DB_NAME, key):
        private(path)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = root / (vault.DB_NAME + suffix)
        if os.path.lexists(sidecar):
            private(sidecar)


def service_store(root: Path, key: Path) -> StoreContext:
    """Only existing, private files. No key generation or data migration."""
    check_paths(root, key)
    master = key.read_text("ascii").strip()
    vault._decode_key(master)
    return StoreContext(str(root), settings={"NYX_VAULT": "on"},
                        credential_getter={"NYX_VAULT_KEY": master}.get)


def record(c, vid, action, outcome):
    c.execute("INSERT INTO audit(ts,vid,action,path,outcome) VALUES(?,?,?,?,?)",
              (vault._now(), vid, action, "service", outcome))


def active(c, vid):
    return c.execute("SELECT 1 FROM secrets WHERE id=? AND id NOT IN (SELECT vid FROM vault_holds)",
                     (vid,)).fetchone() is not None


@dataclass
class Pending:
    vid: int
    fmt: str
    receipt: str
    capability: str
    expires: float
    approved: bool = False


class Custody:
    def __init__(self, client_uid: int, admin_uid: int, store: str, route: vault_model.ModelRoute, api_key: str):
        require(len({os.geteuid(), client_uid, admin_uid}) == 3)
        require(all(0 < uid < 4294967295 and uid != 65534 for uid in (os.geteuid(), client_uid, admin_uid)))
        require(os.path.isabs(store) and os.path.normpath(store) == store)
        require(vault.level() == "on" and vault.backend() == "file" and bool(vault._env_key()))
        require(api_key and api_key.isascii() and api_key.isprintable() and not any(x.isspace() for x in api_key))
        self.client_uid, self.admin_uid = client_uid, admin_uid
        self.store, self.route, self.api_key = store, route, api_key
        self.pending: Pending | None = None
        self.policy = route.serialize()
        self.put_times: deque[float] = deque()
        with closing(vault._open()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            require(c.execute("PRAGMA quick_check").fetchall() == [("ok",)])
            require(not c.execute("SELECT 1 FROM secrets WHERE backend <> 'file' LIMIT 1").fetchone())
            require(c.execute("SELECT 1 FROM meta WHERE k='key_check'").fetchone())
            vault._check_key(c, vault._subkeys(vault._master_key(False))[1], write=False)
            require(vault._model_policy(c) == self.policy)
            c.execute("INSERT OR IGNORE INTO meta(k,v) VALUES('custody','service-v1')")
            require(c.execute("SELECT v FROM meta WHERE k='custody'").fetchone() == ("service-v1",))

    def log(self, vid, action, outcome):
        with closing(vault._open()) as c, c:
            record(c, vid, action, outcome)

    def dispatch(self, uid, msg):
        op = msg.get("op")
        require(uid in (self.client_uid, self.admin_uid))
        if uid == self.client_uid:
            require(msg.get("profile") == self.route.profile and msg.get("store") == self.store)
        require(vault.model_policy() == self.policy)
        if self.pending and time.monotonic() >= self.pending.expires:
            self.log(self.pending.vid, "model_check", "expired")
            self.pending = None
        if op == "doctor":
            return {"backend": "service", "client_uid": self.client_uid, "admin_uid": self.admin_uid,
                    "policy": self.policy, "hold_seconds": HOLD_SECONDS}
        if uid == self.admin_uid:
            return self.admin(op, msg)
        if op == "list":
            after = msg.get("after", 0)
            require(type(after) is int and after >= 0)
            with closing(vault._open()) as c:
                rows = c.execute("SELECT id FROM secrets WHERE id>? AND id NOT IN "
                                 "(SELECT vid FROM vault_holds) ORDER BY id LIMIT 500", (after,))
                return {"ids": [r[0] for r in rows]}
        if op == "put":
            kind, value = msg.get("kind"), msg.get("value")
            require(isinstance(kind, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", kind))
            require(isinstance(value, str) and 0 < len(value.encode()) <= vault_model.MAX_INPUT_BYTES)
            # Dedupe returns the same ID. Bound online equality probes by the client UID.
            now = time.monotonic()
            while self.put_times and self.put_times[0] <= now - 60:
                self.put_times.popleft()
            require(len(self.put_times) < 30)
            self.put_times.append(now)
            vid = vault.put(kind, "", value)
            with closing(vault._open()) as c:
                require(vid and active(c, vid))
            return {"id": vid}
        if op == "begin":
            vid, fmt = msg.get("vid"), msg.get("fmt")
            require(type(vid) is int and isinstance(fmt, str) and fmt in vault_model.FORMATS)
            require(msg.get("policy") == self.policy and self.pending is None)
            with closing(vault._open()) as c, c:
                require(active(c, vid))
                record(c, vid, "model_check", "requested")
            p = Pending(vid, fmt, secrets.token_hex(12), secrets.token_hex(32),
                        time.monotonic() + GRANT_SECONDS)
            self.pending = p
            return {"receipt": p.receipt, "capability": p.capability}
        require(op in ("finish", "cancel"))
        p = self.pending
        require(p and hmac.compare_digest(p.capability, msg.get("capability", "")))
        self.pending = None
        if op == "cancel" or not p.approved or time.monotonic() >= p.expires:
            self.log(p.vid, "model_check", "denied")
            return {"status": "unknown"}
        result = vault_model.check(p.vid, p.fmt, self.policy, self.api_key)
        self.log(p.vid, "model_check", result)
        return {"status": result}

    def admin(self, op, msg):
        p = self.pending
        if op == "pending":
            return {"policy": self.policy, "pending": None if not p else {
                "vid": p.vid, "fmt": p.fmt, "receipt": p.receipt, "approved": p.approved}}
        if op in ("approve", "deny"):
            require(p and not p.approved and msg.get("receipt") == p.receipt)
            self.log(p.vid, "operator", op)
            if op == "approve":
                p.approved = True
            else:
                self.pending = None
            return {}
        with closing(vault._open()) as c, c:
            if op == "audit":
                rows = c.execute("SELECT ts,vid,action,outcome FROM audit WHERE path='service' "
                                 "ORDER BY rowid DESC LIMIT 50")
                return {"audit": list(rows)}
            if op == "held":
                after = msg.get("after", 0)
                require(type(after) is int and after >= 0)
                return {"held": list(c.execute("SELECT vid,deadline,receipt FROM vault_holds "
                                               "WHERE vid>? ORDER BY vid LIMIT 500", (after,)))}
            vid = msg.get("vid")
            require(type(vid) is int and op in ("hold", "restore", "destroy"))
            c.execute("BEGIN IMMEDIATE")
            if op == "hold":
                require(active(c, vid))
                deadline, receipt = int(time.time()) + HOLD_SECONDS + 1, secrets.token_hex(12)
                c.execute("INSERT INTO vault_holds VALUES(?,?,?)", (vid, deadline, receipt))
                if p and p.vid == vid:
                    self.pending = None
                record(c, vid, op, "ok")
                return {"deadline": deadline, "receipt": receipt}
            row = c.execute("SELECT deadline,receipt FROM vault_holds WHERE vid=?", (vid,)).fetchone()
            require(row and row[1] == msg.get("receipt"))
            if op == "destroy":
                require(time.time() >= row[0])
                require(c.execute("DELETE FROM secrets WHERE id=?", (vid,)).rowcount == 1)
            c.execute("DELETE FROM vault_holds WHERE vid=?", (vid,))
            record(c, vid, op, "ok")
        if op == "destroy":
            compacted = vault.wipe() is None
            self.log(vid, "compact", "ok" if compacted else "error")
            return {"deleted": True, "compacted": compacted}
        return {}
