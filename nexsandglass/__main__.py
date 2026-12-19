"""Standalone CLI. Use hermes nyx for the host's own runtime and profile."""
from __future__ import annotations

import argparse
import os
import sys


def main(argv=None):
    from nexsandglass_hermes.cli import add_status_arguments
    from . import status, memory_cli
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["vault-setup"]:
        from . import vault_setup
        return vault_setup.main(args[1:])
    if args[:1] == ["doctor"]:
        from . import doctor
        return doctor.main(args[1:])
    parser = argparse.ArgumentParser(prog="nyx", allow_abbrev=False)
    sub = parser.add_subparsers(required=True)
    memory_cli.add_search_parser(sub)
    sub.add_parser("vault-setup", help="plan or provision a Linux systemd vault")
    sub.add_parser("doctor", help="run the standalone memory health checks")
    p = sub.add_parser("status", help="inspect deployment readiness", allow_abbrev=False)
    p.add_argument("--hermes-home", default=os.getenv("HERMES_HOME"), help="absolute Hermes profile directory")
    add_status_arguments(p)
    setup = sub.add_parser("setup", help="plan installation or upgrade of Nyx in Hermes", allow_abbrev=False)
    setup.add_argument("--hermes-home", help="absolute Hermes profile directory")
    setup.add_argument("--require-isolated", action="store_true", help="require a verified vault service")
    setup.add_argument("--json", action="store_true")
    mode = setup.add_mutually_exclusive_group()
    mode.add_argument("--apply", "--auto", action="store_true", help="apply the plan and verify the provider")
    mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    parsed = parser.parse_args(args)
    if args[:1] == ["search"]:
        return memory_cli.cmd_search(parsed)
    if args[:1] == ["setup"]:
        from nexsandglass_hermes import deploy
        return deploy.emit(parsed)
    return status.emit(parsed, parsed.hermes_home)


if __name__ == "__main__":
    sys.exit(main())
