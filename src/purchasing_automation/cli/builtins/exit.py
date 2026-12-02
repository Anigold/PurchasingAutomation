from __future__ import annotations

from ..command import Command
from ..result import CommandResult


class Exit(Command):
    name = "exit"
    aliases = ("quit",)
    description = "Exit the CLI and release registered resources."
    group = "Built-in"

    def command(self, args: list[str]) -> CommandResult:
        self.arguments().parse_args(args)
        return CommandResult(exit_requested=True)
