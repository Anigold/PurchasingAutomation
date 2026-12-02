"""Application settings: compose CLI, logging, and database configurations."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .cli.config import CLIConfig, CLIConfigurationError
from .database import DatabaseConfig, DatabaseConfigurationError
from .logging import LoggingConfig, LoggingConfigurationError
from .integrations.craftable.config import CraftableConfig, CraftableConfigurationError


class ConfigurationError(ValueError):
    """A selected application configuration file cannot be used."""


@dataclass(frozen=True, slots=True)
class AppConfig:
    data_dir: Path
    cli: CLIConfig
    logging: LoggingConfig
    database: DatabaseConfig
    craftable: CraftableConfig
    craftable_snapshot_dir: Path


def load_config(
    path: str | Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> AppConfig:
    """Prefer an explicit file, then PURCHASING_CONFIG, then ./purchasing.toml."""
    environ = os.environ if environ is None else environ
    cwd = Path.cwd() if cwd is None else cwd
    selected = path if path is not None else environ.get("PURCHASING_CONFIG")
    if selected is None:
        candidate = cwd / "purchasing.toml"
        if not candidate.exists():
            return _parse_config({}, cwd)
    else:
        candidate = Path(selected).expanduser()
        if not candidate.is_absolute():
            candidate = cwd / candidate
    try:
        with candidate.open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(f"Could not load configuration {candidate}: {exc}") from exc
    return _parse_config(data, candidate.resolve().parent)


def _parse_config(data: dict[str, Any], base_dir: Path) -> AppConfig:
    allowed = {
        "cli": {"title", "prompt", "history_enabled", "mouse_support", "max_console_lines"},
        "paths": {"data_dir", "history_file", "log_file", "database_file", "craftable_snapshots"},
        "logging": {"level", "console_level", "console_enabled", "max_bytes", "backup_count"},
        "database": {"timeout_seconds"},
        "craftable": {"base_url", "username_env", "password_env", "headless", "timeout_seconds", "stores"},
    }
    for section, values in data.items():
        if section not in allowed:
            raise ConfigurationError(f"Unknown configuration section: {section}")
        if not isinstance(values, dict):
            raise ConfigurationError(f"Configuration section {section} must be a table.")
        unknown = values.keys() - allowed[section]
        if unknown:
            raise ConfigurationError(f"Unknown {section} setting(s): {', '.join(sorted(unknown))}")

    paths: dict[str, Path] = {}
    for name, value in data.get("paths", {}).items():
        if not isinstance(value, str) or not value.strip():
            raise ConfigurationError(f"paths.{name} must be a nonempty string.")
        resolved = Path(value).expanduser()
        paths[name] = (resolved if resolved.is_absolute() else base_dir / resolved).resolve()
    data_dir = paths.get("data_dir", Path.home() / ".purchasing-automation").resolve()
    try:
        cli = CLIConfig(
            history_file=paths.get("history_file", data_dir / "history"),
            **data.get("cli", {}),
        )
        logging = LoggingConfig(
            file=paths.get("log_file", data_dir / "logs/purchasing.log"),
            **data.get("logging", {}),
        )
        database = DatabaseConfig(
            file=paths.get("database_file", data_dir / "purchasing.sqlite3"),
            **data.get("database", {}),
        )
        craftable = CraftableConfig(**data.get("craftable", {}))
    except (CLIConfigurationError, LoggingConfigurationError, DatabaseConfigurationError,
            CraftableConfigurationError) as exc:
        raise ConfigurationError(str(exc)) from exc
    return AppConfig(data_dir=data_dir, cli=cli, logging=logging, database=database, craftable=craftable,
                     craftable_snapshot_dir=paths.get("craftable_snapshots", data_dir / "craftable/snapshots"))
