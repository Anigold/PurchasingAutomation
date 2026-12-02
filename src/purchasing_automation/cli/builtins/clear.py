from __future__ import annotations

from ..command import Command
from ..result import CommandResult


class Clear(Command):
    name = "clear"
    description = "Clear the console, details panel, or both."
    group = "Built-in"

    def arguments(self):
        parser = super().arguments()
        parser.add_argument("target", nargs="?", default="both",
                            choices=["console", "details", "both"], help="Panel(s) to clear.")
        return parser

    def command(self, args: list[str]) -> CommandResult:
        target = self.arguments().parse_args(args).target
        return CommandResult(clear_target="side" if target == "details" else target)
