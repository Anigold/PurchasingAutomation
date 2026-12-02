"""Settings for command input and terminal presentation only."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class CLIConfigurationError(ValueError):
    """The CLI's presentation settings are invalid."""


@dataclass(frozen=True, slots=True)
class CLIConfig:
    title: str = "Purchasing Automation"
    prompt: str = "Purchasing> "
    history_file: Path = field(default_factory=lambda: Path.home() / ".purchasing-automation/history")
    history_enabled: bool = True
    mouse_support: bool = True
    max_console_lines: int = 2000

    def __post_init__(self) -> None:
        object.__setattr__(self, "history_file", Path(self.history_file).expanduser().resolve())
        if not isinstance(self.title, str) or not self.title.strip():
            raise CLIConfigurationError("cli.title must be a nonempty string.")
        if not isinstance(self.prompt, str) or not self.prompt:
            raise CLIConfigurationError("cli.prompt must be a nonempty string.")
        for name in ("history_enabled", "mouse_support"):
            if type(getattr(self, name)) is not bool:
                raise CLIConfigurationError(f"cli.{name} must be a boolean.")
        if type(self.max_console_lines) is not int or self.max_console_lines < 1:
            raise CLIConfigurationError("cli.max_console_lines must be a positive integer.")
