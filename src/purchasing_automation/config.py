"""Runtime settings; paths belong here rather than in individual commands."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


class ConfigurationError(ValueError):
    """A selected configuration file cannot be used."""


@dataclass(frozen=True, slots=True)
class CLIConfig:
    title: str = "Purchasing Automation"
    prompt: str = "Purchasing> "
    data_dir: Path = field(default_factory=lambda: Path.home() / ".purchasing-automation")
    history_file: Path | None = None
    log_file: Path | None = None
    history_enabled: bool = True
    mouse_support: bool = True
    max_console_lines: int = 2000
    log_level: str = "INFO"
    log_console_level: str = "INFO"
    log_max_bytes: int = 2_000_000
    log_backup_count: int = 3

    def __post_init__(self) -> None:
        data_dir = Path(self.data_dir).expanduser().resolve()
        object.__setattr__(self, "data_dir", data_dir)
        object.__setattr__(self, "history_file", self._path(self.history_file, data_dir / "history"))
        object.__setattr__(self, "log_file", self._path(self.log_file, data_dir / "logs/purchasing.log"))
        if not isinstance(self.title, str) or not self.title.strip():
            raise ConfigurationError("cli.title must be a nonempty string.")
        if not isinstance(self.prompt, str) or not self.prompt:
            raise ConfigurationError("cli.prompt must be a nonempty string.")
        for name in ("history_enabled", "mouse_support"):
            if type(getattr(self, name)) is not bool:
                raise ConfigurationError(f"cli.{name} must be a boolean.")
        if type(self.max_console_lines) is not int or self.max_console_lines < 1:
            raise ConfigurationError("cli.max_console_lines must be a positive integer.")
        for field_name, setting in (("log_level", "level"), ("log_console_level", "console_level")):
            value = getattr(self, field_name)
            if not isinstance(value, str) or value.upper() not in {
                "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"
            }:
                raise ConfigurationError(
                    f"logging.{setting} must be DEBUG, INFO, WARNING, ERROR, or CRITICAL."
                )
            object.__setattr__(self, field_name, value.upper())
        for field_name, setting in (
            ("log_max_bytes", "max_bytes"), ("log_backup_count", "backup_count")
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value < 1:
                raise ConfigurationError(f"logging.{setting} must be a positive integer.")

    @staticmethod
    def _path(value: Path | None, default: Path) -> Path:
        return Path(default if value is None else value).expanduser().resolve()


def load_config(
    path: str | Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> CLIConfig:
    """Prefer an explicit file, then PURCHASING_CONFIG, then ./purchasing.toml."""
    environ = os.environ if environ is None else environ
    cwd = Path.cwd() if cwd is None else cwd
    selected = path if path is not None else environ.get("PURCHASING_CONFIG")
    if selected is None:
        candidate = cwd / "purchasing.toml"
        if not candidate.exists():
            return CLIConfig()
    else:
        candidate = Path(selected).expanduser()
        if not candidate.is_absolute():
            candidate = cwd / candidate
    try:
        with candidate.open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(f"Could not load configuration {candidate}: {exc}") from exc

    allowed = {
        "cli": {"title", "prompt", "history_enabled", "mouse_support", "max_console_lines"},
        "paths": {"data_dir", "history_file", "log_file"},
        "logging": {"level", "console_level", "max_bytes", "backup_count"},
    }
    for section, values in data.items():
        if section not in allowed:
            raise ConfigurationError(f"Unknown configuration section: {section}")
        if not isinstance(values, dict):
            raise ConfigurationError(f"Configuration section {section} must be a table.")
        unknown = values.keys() - allowed[section]
        if unknown:
            raise ConfigurationError(f"Unknown {section} setting(s): {', '.join(sorted(unknown))}")

    values: dict[str, Any] = dict(data.get("cli", {}))
    for name, value in data.get("paths", {}).items():
        if not isinstance(value, str) or not value.strip():
            raise ConfigurationError(f"paths.{name} must be a nonempty string.")
        resolved = Path(value).expanduser()
        values[name] = resolved if resolved.is_absolute() else candidate.resolve().parent / resolved
    logging_fields = {
        "level": "log_level", "console_level": "log_console_level",
        "max_bytes": "log_max_bytes", "backup_count": "log_backup_count",
    }
    for name, value in data.get("logging", {}).items():
        values[logging_fields[name]] = value
    return CLIConfig(**values)
