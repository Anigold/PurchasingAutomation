"""Command execution and lifecycle. Constructing a CLI does not open a terminal."""

from __future__ import annotations

import logging
import shlex
import time
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from purchasing_automation.config import CLIConfig
from purchasing_automation.logging_setup import get_logger

from .command import Command, CommandHelp, CommandUsageError
from .context import CommandContext
from .registry import CommandRegistry
from .result import CommandResult

if TYPE_CHECKING:
    from purchasing_automation.logging_setup import LogManager


class CLI:
    def __init__(self, config: CLIConfig | None = None, *, services: Mapping[str, Any] | None = None,
                 logger: logging.Logger | None = None, log_manager: LogManager | None = None) -> None:
        self.config = config or CLIConfig()
        self.logger = logger or get_logger("cli")
        self.log_manager = log_manager
        self.commands = CommandRegistry()
        self.context = CommandContext(
            cli=self, config=self.config, logger=self.logger,
            services=MappingProxyType(dict(services or {})),
        )
        self.exit_requested = False
        self.closed = False
        self.cleanup_errors: list[Exception] = []
        self._cleanup_callbacks: list[Callable[[], object]] = []
        self.load_commands_from_package("purchasing_automation.cli.builtins")

    def register_command(self, command_type: type[Command]) -> Command:
        command = command_type(self.context)
        self.commands.register(command)
        return command

    def load_commands_from_package(self, package_name: str,
                                   context: CommandContext | None = None) -> int:
        count = self.commands.load_package(package_name, context or self.context)
        self.logger.debug("Loaded %s commands from %s", count, package_name)
        return count

    def handle_command(self, raw: str) -> CommandResult:
        """Parse shell-style quoting, then dispatch; safe for an interactive loop."""
        try:
            tokens = shlex.split(raw)
        except ValueError as exc:
            self.logger.warning("Command input could not be parsed: %s", exc)
            return CommandResult.error(f"Could not parse command: {exc}", exit_code=2)
        if not tokens:
            return CommandResult()
        return self.execute(tokens[0], tokens[1:])

    def execute(self, command_name: str, args: Sequence[str] = ()) -> CommandResult:
        """Run an already-tokenized command (e.g. from sys.argv or another program)."""
        if self.closed:
            return CommandResult.error("This CLI has been closed.")
        command = self.commands.get(command_name)
        if command is None:
            self.logger.warning("Unknown command: %s", command_name)
            return CommandResult.error(
                f"Unknown command: {command_name!r}. Type 'help' to list commands.", exit_code=2
            )
        # Arguments may eventually contain credentials; log names, not raw input.
        self.logger.info("Executing command %s", command.name)
        started = time.perf_counter()
        exception_logged = False
        try:
            result = command.command(list(args))
            if result is None:
                result = CommandResult()
            if not isinstance(result, CommandResult):
                raise TypeError(f"{command.name} must return CommandResult or None.")
        except CommandHelp as exc:
            result = CommandResult.text(str(exc).rstrip())
        except CommandUsageError as exc:
            result = CommandResult.error(str(exc), exit_code=2)
        except SystemExit as exc:
            # Also protect the loop from commands using a plain argparse parser.
            if exc.code in (None, 0):
                result = CommandResult()
            else:
                result = CommandResult.error(
                    "The command rejected its arguments. Use 'help " + command.name + "'.", exit_code=2
                )
        except KeyboardInterrupt:
            result = CommandResult.error("Command interrupted.", exit_code=130)
        except Exception as exc:
            self.logger.exception("Command %s failed", command.name, extra={"command": command.name})
            exception_logged = True
            result = CommandResult.error(f"{command.name}: {exc}")
        self.exit_requested = self.exit_requested or result.exit_requested
        duration = time.perf_counter() - started
        level = (logging.INFO if result.exit_code == 0 else
                 logging.WARNING if result.exit_code in {2, 130} else logging.ERROR)
        if result.kind == "error" and result.exit_code not in {2, 130} and not exception_logged:
            self.logger.error("Command %s reported an error: %s", command.name, result.payload)
        self.logger.log(
            level, "Command %s finished (status=%s, duration=%.3fs)",
            command.name, result.exit_code, duration,
            extra={"command": command.name, "exit_code": result.exit_code,
                   "duration_seconds": duration},
        )
        return result

    def register_cleanup(self, callback: Callable[[], object]) -> None:
        """Register cleanup for an owned browser/session; callbacks run last-in first-out."""
        if self.closed:
            raise RuntimeError("Cannot register cleanup on a closed CLI.")
        self._cleanup_callbacks.append(callback)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.exit_requested = True
        while self._cleanup_callbacks:
            callback = self._cleanup_callbacks.pop()
            try:
                callback()
            except Exception as exc:
                self.cleanup_errors.append(exc)
                self.logger.exception("Cleanup callback failed")
        self.logger.info("CLI closed (cleanup_errors=%s)", len(self.cleanup_errors))

    def start(self, welcome_screen: str | None = None, *, plain: bool = False) -> int:
        from .terminal import run_interactive

        try:
            return run_interactive(self, welcome_screen=welcome_screen, plain=plain)
        finally:
            self.close()

    def __enter__(self) -> CLI:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
