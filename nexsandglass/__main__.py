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
    pulse = sub.add_parser("pulse-check", help="check synthetic interests or score Pulse feedback", allow_abbrev=False)
    pulse.add_argument("--outcomes", metavar="JSON", help="score de-identified report outcomes instead of replaying")
    voice = sub.add_parser("voice-check", help="test voice recall on isolated synthetic data", allow_abbrev=False)
    inputs = voice.add_mutually_exclusive_group()
    inputs.add_argument("--questions", action="store_true", help="print the fixed questions and exit")
    inputs.add_argument("--transcripts", metavar="JSON", help="substitute final transcripts of the test questions")
    voice.add_argument("--gguf", metavar="FILE", help="also test a trusted local model via llama-cpp-python")
    sub.add_parser("vault-setup", help="plan or provision a Linux systemd vault")
    sub.add_parser("doctor", help="run the standalone memory health checks")
    p = sub.add_parser("status", help="inspect deployment readiness", allow_abbrev=False)
    p.add_argument("--hermes-home", default=os.getenv("HERMES_HOME"), help="absolute Hermes profile directory")
    add_status_arguments(p)
    setup = sub.add_parser("setup", help="plan installation or upgrade of Nyx in Hermes", allow_abbrev=False)
    recover = sub.add_parser("recover", help="inspect or recover a Hermes setup", allow_abbrev=False)
    recover.add_argument("--rollback", metavar="BACKUP", help="restore a named profile backup")
    for command in (setup, recover):
        command.add_argument("--hermes-home", help="absolute Hermes profile directory")
        command.add_argument("--require-isolated", action="store_true", help="require a verified vault service")
        command.add_argument("--json", action="store_true")
        mode = command.add_mutually_exclusive_group()
        flags = ["--apply", "--auto"] if command is setup else ["--apply"]
        mode.add_argument(*flags, action="store_true", help="apply the plan")
        mode.add_argument("--dry-run", action="store_true", help="preview only (default)")
    parsed = parser.parse_args(args)
    if args[:1] == ["pulse-check"]:
        from . import pulse_check
        return pulse_check.run(parsed)
    if args[:1] == ["voice-check"]:
        from . import voice_check
        return voice_check.run(parsed)
    if args[:1] == ["search"]:
        return memory_cli.cmd_search(parsed)
    if args[:1] in (["setup"], ["recover"]):
        from nexsandglass_hermes import deploy
        return deploy.emit(parsed)
    return status.emit(parsed, parsed.hermes_home)


if __name__ == "__main__":
    sys.exit(main())
