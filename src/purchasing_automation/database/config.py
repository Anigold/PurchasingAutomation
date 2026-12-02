"""Database settings independent of application configuration and the CLI."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path


class DatabaseConfigurationError(ValueError):
    """Invalid database settings."""


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    file: Path
    timeout_seconds: float = 5.0

    def __post_init__(self) -> None:
        if not isinstance(self.file, Path):
            raise DatabaseConfigurationError("Database file must be a pathlib.Path.")
        value = self.timeout_seconds
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value <= 0):
            raise DatabaseConfigurationError("Database timeout_seconds must be a positive finite number.")

