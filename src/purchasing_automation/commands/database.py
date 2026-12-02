"""Inspect and initialize the application's configured database."""

from __future__ import annotations

from ..cli.command import Command
from ..cli.result import CommandResult


class DatabaseCommand(Command):
    name = "db"
    description = "Show database settings and record counts, or initialize the schema."
    group = "Application"

    def arguments(self):
        parser = super().arguments()
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--status", action="store_true", help="Show file, schema version, and counts (default).")
        mode.add_argument("--init", action="store_true", help="Create or migrate the schema without deleting data.")
        return parser

    def command(self, args: list[str]) -> CommandResult:
        parsed = self.arguments().parse_args(args)
        database = self.context.service("database")
        if parsed.init:
            database.initialize()
        return CommandResult.object(database.status(), title="Database",
                                    summary="Database ready." if parsed.init else "")
