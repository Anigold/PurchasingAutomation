from __future__ import annotations

from purchasing_automation import __version__

from ..command import Command
from ..result import CommandResult


class About(Command):
    name = "about"
    description = "Show application information and configured paths."
    group = "Built-in"

    def command(self, args: list[str]) -> CommandResult:
        self.arguments().parse_args(args)
        return CommandResult.object(
            {"Application": self.context.config.title, "Version": __version__,
             "Commands": len(self.context.cli.commands.canonical()),
             "Data directory": self.context.config.data_dir,
             "History": self.context.config.history_file if self.context.config.history_enabled else "Disabled",
             "Log": self.context.config.log_file,
             "Log levels (file / console)": (f"{self.context.config.log_level} / "
                                              f"{self.context.config.log_console_level}"),
             "Services": ", ".join(sorted(self.context.services)) or "None connected yet"},
            title="About",
        )
