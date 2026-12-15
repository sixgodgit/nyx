"""Standalone CLI. Use hermes nyx for the host's own runtime and profile."""
from __future__ import annotations

import argparse
import os
import sys


def main(argv=None):
    from nexsandglass_hermes.cli import add_status_arguments
    from . import status
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["doctor"]:
        from . import doctor
        return doctor.main(args[1:])
    parser = argparse.ArgumentParser(prog="nyx", allow_abbrev=False)
    sub = parser.add_subparsers(required=True)
    sub.add_parser("doctor", help="run the standalone memory health checks")
    p = sub.add_parser("status", help="inspect deployment readiness", allow_abbrev=False)
    p.add_argument("--hermes-home", default=os.getenv("HERMES_HOME"), help="absolute Hermes profile directory")
    add_status_arguments(p)
    parsed = parser.parse_args(args)
    return status.emit(parsed, parsed.hermes_home)


if __name__ == "__main__":
    sys.exit(main())
