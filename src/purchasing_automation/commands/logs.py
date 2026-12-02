"""Inspect current log output without leaving the CLI."""

from __future__ import annotations

import argparse

from ..cli.command import Command
from ..cli.result import CommandResult


def _line_count(value: str) -> int:
    try:
        count = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Line count must be an integer from 1 to 1000.") from exc
    if not 1 <= count <= 1000:
        raise argparse.ArgumentTypeError("Line count must be between 1 and 1000.")
    return count


class Logs(Command):
    name = "logs"
    description = "View recent log lines or logging settings."
    group = "Application"

    def arguments(self):
        parser = super().arguments()
        parser.add_argument("--lines", "-n", type=_line_count, default=100,
                            help="Number of recent lines to display (1–1000; default: 100).")
        parser.add_argument("--status", action="store_true", help="Show logging configuration.")
        return parser

    def command(self, args: list[str]) -> CommandResult:
        parsed = self.arguments().parse_args(args)
        service = self.context.service("logging")
        if parsed.status:
            return CommandResult.object(service.status(), title="Logging settings")
        lines = service.tail(parsed.lines)
        return CommandResult.text(
            "\n".join(lines) if lines else "No log entries yet.",
            target="side", title="Recent logs", summary=f"Log file: {service.status()['File']}",
        )
