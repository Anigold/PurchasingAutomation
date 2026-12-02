"""Inspect current log output without leaving the CLI."""

from __future__ import annotations

import argparse

from purchasing_automation.logging_setup import read_log_tail

from ..command import Command
from ..result import CommandResult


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
    group = "Built-in"

    def arguments(self):
        parser = super().arguments()
        parser.add_argument("--lines", "-n", type=_line_count, default=100,
                            help="Number of recent lines to display (1–1000; default: 100).")
        parser.add_argument("--status", action="store_true", help="Show logging configuration.")
        return parser

    def command(self, args: list[str]) -> CommandResult:
        parsed = self.arguments().parse_args(args)
        config = self.context.config
        manager = self.context.cli.log_manager
        if parsed.status:
            return CommandResult.object(
                {"File": config.log_file, "File level": config.log_level,
                 "Console level": config.log_console_level,
                 "Rotation size (bytes)": config.log_max_bytes,
                 "Rotated backups": config.log_backup_count,
                 "Session": manager.session_id if manager is not None else "Not managed",
                 "Active": manager.started if manager is not None else False},
                title="Logging settings",
            )
        assert config.log_file is not None
        lines = (manager.tail(parsed.lines) if manager is not None
                 else read_log_tail(config.log_file, parsed.lines))
        return CommandResult.text(
            "\n".join(lines) if lines else "No log entries yet.",
            target="side", title="Recent logs", summary=f"Log file: {config.log_file}",
        )
