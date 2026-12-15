"""Linux vault service and separate operator console. No plaintext read command."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import sys

from .core import secret_vault as vault, vault_client as client
from .core.vault_custody import Custody, check_paths, private, require, service_store
from .core.vault_model import ModelRoute


def handle(sock, custody, args):
    sock.settimeout(2)
    uid = client.peer(sock)
    if uid not in (custody.admin_uid, custody.client_uid):
        return
    # Validate custody before any DB access, even the denial audit.
    check_paths(args.root, args.key)
    private(args.api_key)
    private(args.api_key.parent, directory=True)
    try:
        msg = client.receive(sock)
        result = custody.dispatch(uid, msg)
        client.send(sock, {"ok": True, **result})
    except Exception:
        # Never pass a request, model response or Python exception to the journal.
        custody.log(None, "admin" if uid == custody.admin_uid else "client", "denied")
        client.send(sock, {"ok": False})


def serve(args):
    import fcntl
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    require(not client.configured() and not os.getenv("NYX_VAULT_KEY"))
    store = service_store(args.root, args.key)
    private(args.api_key)
    private(args.api_key.parent, directory=True)
    require(args.api_key.is_absolute() and args.api_key.resolve() == args.api_key)
    require(not args.api_key.is_relative_to(args.root) and args.key != args.api_key)
    route = ModelRoute(args.endpoint, args.model, args.profile)
    with store.bind(), socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        with (args.root / ".custody.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            listener.bind(client.address(args.name))
            custody = Custody(args.client_uid, args.admin_uid, args.client_store, route,
                              args.api_key.read_text("ascii").strip())
            listener.listen(16)
            while True:
                conn, _ = listener.accept()
                with conn:
                    try:
                        handle(conn, custody, args)
                    except Exception:
                        print("vault service request failed", file=sys.stderr)


def main(argv=None):
    cli = argparse.ArgumentParser(prog="python -m nexsandglass.vault_service", allow_abbrev=False)
    cli.add_argument("--target", default=os.environ.get("NYX_VAULT_SERVICE"), help="service UID:name")
    sub = cli.add_subparsers(dest="op", required=True)
    s = sub.add_parser("serve")
    for arg in ("root", "key", "api-key"):
        s.add_argument("--" + arg, required=True, type=Path)
    for arg in ("client-uid", "admin-uid"):
        s.add_argument("--" + arg, required=True, type=int)
    for arg in ("name", "client-store", "profile", "endpoint", "model"):
        s.add_argument("--" + arg, required=True)
    sub.add_parser("held").add_argument("--after", type=int, default=0, help="IDs above this number (500 per page)")
    for op in ("doctor", "pending", "audit"):
        sub.add_parser(op)
    for op in ("approve", "deny", "hold", "restore", "destroy"):
        cmd = sub.add_parser(op)
        if op in ("hold", "restore", "destroy"):
            cmd.add_argument("id")
        if op != "hold":
            cmd.add_argument("receipt")
    args = cli.parse_args(argv)
    try:
        if args.op == "serve":
            serve(args)
            return 0
        fields = {"after": args.after} if args.op == "held" else {}
        if hasattr(args, "id"):
            fields["vid"] = vault.parse_id(args.id)
            require(fields["vid"])
        if hasattr(args, "receipt"):
            fields["receipt"] = args.receipt
        if args.op == "approve":
            info = client.rpc(args.target, "pending")
            require(info["pending"] and info["pending"]["receipt"] == args.receipt)
            print(json.dumps(info))
        if args.op in ("hold", "approve", "destroy"):
            phrase = args.op + (" v" + str(fields["vid"]) if "vid" in fields else "")
            require(input(f"Type {phrase!r} to confirm: ") == phrase)
        print(json.dumps(client.rpc(args.target, args.op, **fields)))
        return 0
    except Exception:
        print("Vault service unavailable or operation refused.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
