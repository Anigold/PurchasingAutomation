"""Logging configuration usable by scripts, services, or a terminal application."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class LoggingConfigurationError(ValueError):
    """The logging settings are invalid."""


@dataclass(frozen=True, slots=True)
class LoggingConfig:
    file: Path = field(default_factory=lambda: Path.home() / ".purchasing-automation/logs/purchasing.log")
    level: str = "INFO"
    console_level: str = "INFO"
    max_bytes: int = 2_000_000
    backup_count: int = 3
    console_enabled: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "file", Path(self.file).expanduser().resolve())
        if not isinstance(self.console_enabled, bool):
            raise LoggingConfigurationError("logging.console_enabled must be a boolean.")
        for name in ("level", "console_level"):
            value = getattr(self, name)
            if not isinstance(value, str) or value.upper() not in {
                "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"
            }:
                raise LoggingConfigurationError(
                    f"logging.{name} must be DEBUG, INFO, WARNING, ERROR, or CRITICAL."
                )
            object.__setattr__(self, name, value.upper())
        for name in ("max_bytes", "backup_count"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise LoggingConfigurationError(f"logging.{name} must be a positive integer.")
