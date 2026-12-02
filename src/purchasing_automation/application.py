"""Wire purchasing services and command packages into the reusable CLI."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from .cli import CLI
from .cli.config import CLIConfig
from .config import AppConfig
from .database import Database
from .integrations.craftable.browser import CraftableBot
from .orchestration import CraftableSynchronization


def create_services(config: AppConfig) -> dict[str, Any]:
    """Construct dependencies without opening a browser or database connection."""
    database = Database(config.database)
    craftable = CraftableBot(config.craftable)
    return {"database": database,
            "craftable_sync": CraftableSynchronization(database, craftable, config.craftable_snapshot_dir)}


def create_cli(config: CLIConfig | None = None, *, services: Mapping[str, Any] | None = None,
               logger: logging.Logger | None = None) -> CLI:
    cli = CLI(config, services=services, logger=logger)
    cli.load_commands_from_package("purchasing_automation.commands")
    return cli
