"""Deterministic command discovery with collision checks."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import re
from collections.abc import Iterator, Mapping

from .command import Command
from .context import CommandContext


class CommandRegistrationError(ValueError):
    """Command packages cannot be loaded safely or unambiguously."""


class CommandRegistry(Mapping[str, Command]):
    def __init__(self) -> None:
        self._commands: dict[str, Command] = {}

    def __getitem__(self, name: str) -> Command:
        return self._commands[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._commands)

    def __len__(self) -> int:
        return len(self._commands)

    def canonical(self) -> tuple[Command, ...]:
        return tuple(self._commands[name] for name in sorted(self._commands)
                     if name == self._commands[name].name)

    def register(self, *commands: Command) -> None:
        pending: dict[str, Command] = {}
        for command in commands:
            for name in (command.name, *command.aliases):
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name):
                    raise CommandRegistrationError(f"Invalid command name: {name!r}")
                if name in self._commands or name in pending:
                    raise CommandRegistrationError(f"Command name or alias already registered: {name}")
                pending[name] = command
        self._commands.update(pending)

    def load_package(self, package_name: str, context: CommandContext) -> int:
        """Discover concrete, locally defined subclasses, including nested packages.

        Validate the complete batch before adding anything. Re-exported command
        classes are ignored so importing a helper never registers it twice.
        """
        try:
            package = importlib.import_module(package_name)
            if not hasattr(package, "__path__"):
                raise CommandRegistrationError(f"Not a command package: {package_name}")
            modules = [package_name, *sorted(
                info.name for info in pkgutil.walk_packages(package.__path__, f"{package_name}.")
            )]
            commands = []
            seen: set[type[Command]] = set()
            for module_name in modules:
                module = importlib.import_module(module_name)
                for _, cls in inspect.getmembers(module, inspect.isclass):
                    if (cls not in seen and cls.__module__ == module_name and cls is not Command
                            and issubclass(cls, Command) and not inspect.isabstract(cls)):
                        commands.append(cls(context))
                        seen.add(cls)
            self.register(*commands)
            return len(commands)
        except CommandRegistrationError:
            raise
        except Exception as exc:
            raise CommandRegistrationError(f"Could not load command package {package_name}: {exc}") from exc
