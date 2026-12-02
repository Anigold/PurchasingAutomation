"""Wire purchasing services and command packages into the reusable CLI."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from .cli import CLI
from .cli.config import CLIConfig


def create_cli(config: CLIConfig | None = None, *, services: Mapping[str, Any] | None = None,
               logger: logging.Logger | None = None) -> CLI:
    cli = CLI(config, services=services, logger=logger)
    cli.load_commands_from_package("purchasing_automation.commands")
    return cli
