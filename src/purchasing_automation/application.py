"""Wire purchasing services and command packages into the reusable CLI."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from .cli import CLI
from .config import CLIConfig
from .logging_setup import LogManager


def create_cli(config: CLIConfig | None = None, *, services: Mapping[str, Any] | None = None,
               logger: logging.Logger | None = None, log_manager: LogManager | None = None) -> CLI:
    cli = CLI(config, services=services, logger=logger, log_manager=log_manager)
    cli.load_commands_from_package("purchasing_automation.commands")
    return cli
