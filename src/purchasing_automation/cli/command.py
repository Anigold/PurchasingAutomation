"""The small contract implemented by each command module."""

from __future__ import annotations

import argparse
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Iterable, TextIO

if TYPE_CHECKING:
    from .completion import CompletionItem
    from .context import CommandContext
    from .result import CommandResult


class CommandHelp(Exception):
    """Help requested inside an interactive session."""


class CommandUsageError(ValueError):
    """Invalid arguments, without exiting the Python process."""


class CommandParser(argparse.ArgumentParser):
    """Argparse parser whose help and errors are returned through the CLI."""

    def error(self, message: str) -> None:
        raise CommandUsageError(f"{self.format_usage().rstrip()}\n{self.prog}: {message}")

    def exit(self, status: int = 0, message: str | None = None) -> None:
        if status == 0:
            raise CommandHelp(message or self.format_help())
        raise CommandUsageError(message or self.format_usage())

    def print_help(self, file: TextIO | None = None) -> None:
        if file is None:
            raise CommandHelp(self.format_help())
        super().print_help(file)


class Command(ABC):
    name: str
    description: str = ""
    aliases: tuple[str, ...] = ()
    group: str = "Automations"

    def __init__(self, context: CommandContext) -> None:
        self.context = context

    def arguments(self) -> CommandParser:
        return CommandParser(prog=self.name, description=self.description)

    def autocomplete(self, flag: str, text: str) -> Iterable[str | tuple[str, str] | CompletionItem]:
        """Return candidates for a flag, or for a positional argument when flag is empty."""
        return ()

    @abstractmethod
    def command(self, args: list[str]) -> CommandResult | None:
        """Parse arguments, call a service, and return a display-independent result."""
        raise NotImplementedError
