from __future__ import annotations

from ..command import Command
from ..result import CommandResult


class Help(Command):
    name = "help"
    description = "List commands, or show usage for one command."
    group = "Built-in"

    def arguments(self):
        parser = super().arguments()
        parser.add_argument("command", nargs="?", help="Command name or alias.")
        return parser

    def autocomplete(self, flag: str, text: str):
        return self.context.cli.commands.keys()

    def command(self, args: list[str]) -> CommandResult:
        selected = self.arguments().parse_args(args).command
        if selected:
            command = self.context.cli.commands.get(selected)
            if command is None:
                return CommandResult.error(f"Unknown command: {selected!r}.", exit_code=2)
            return CommandResult.text(command.arguments().format_help().rstrip(),
                                      target="side", title=f"Help: {command.name}")
        return CommandResult.table(
            columns=["Command", "Aliases", "Description"],
            rows=[[command.name, ", ".join(command.aliases), command.description]
                  for command in self.context.cli.commands.canonical()],
            title="Available commands",
            summary="Use 'help <command>' for arguments and options.",
        )
