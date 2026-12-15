"""Small Linux-only transport. Verify the service UID before sending any data."""
from __future__ import annotations

import json
import os
import re
import socket
import struct
import sys

from . import store_context

MAX_PACKET = 96 * 1024


class Unavailable(Exception):
    pass


def configured() -> bool:
    return ("NYX_VAULT_SERVICE" in os.environ or
            os.getenv("NYX_VAULT_BACKEND", "").strip().lower() == "service")


def address(name: str) -> str:
    if sys.platform != "linux" or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", name):
        raise Unavailable()
    return "\0nyx-vault-v1." + name


def peer(sock: socket.socket) -> int:
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"))
    return struct.unpack("iII", raw)[1]


def send(sock: socket.socket, message: dict) -> None:
    data = json.dumps(message, ensure_ascii=False, allow_nan=False).encode()
    if len(data) > MAX_PACKET or sock.send(data) != len(data):
        raise Unavailable()


def receive(sock: socket.socket) -> dict:
    data = sock.recv(MAX_PACKET + 1)
    if len(data) > MAX_PACKET:
        raise Unavailable()
    message = json.loads(data.decode())
    if not isinstance(message, dict):
        raise Unavailable()
    return message


def rpc(target: str, op: str, **fields) -> dict:
    try:
        uid, name = target.split(":", 1)
        path = address(name)
        if not uid.isdecimal() or int(uid) in (0, 65534, os.geteuid()):
            raise Unavailable()
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as sock:
            sock.settimeout(15 if op == "finish" else 2)
            sock.connect(path)
            if peer(sock) != int(uid):
                raise Unavailable()
            send(sock, {"op": op, **fields})
            reply = receive(sock)
        if reply.get("ok") is not True:
            raise Unavailable()
        return reply
    except Exception:
        raise Unavailable() from None


def request(op: str, **fields) -> dict:
    """Bind the host's actual store and profile, never paths from a tool call."""
    from . import credentials, secret_vault as vault
    from nexsandglass_hermes import hermes_home

    store = store_context.current()
    profile = store.profile_id if store else hermes_home()
    if (not profile or not os.path.isabs(profile) or vault.level() != "on"
            or any(os.environ.get(k) or credentials.get(k)
                   for k in ("NYX_VAULT_KEY", "NYX_VAULT_MODEL_API_KEY"))
            or os.path.lexists(vault.key_path()) or os.path.lexists(vault.db_path())):
        raise Unavailable()
    return rpc(os.getenv("NYX_VAULT_SERVICE", ""), op, profile=os.path.realpath(profile),
               store=os.path.realpath(os.path.dirname(vault.db_path())), **fields)
