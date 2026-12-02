"""Explicit dependencies shared by commands."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Mapping

from purchasing_automation.config import CLIConfig

if TYPE_CHECKING:
    from .cli import CLI


@dataclass(slots=True)
class CommandContext:
    cli: CLI
    config: CLIConfig
    logger: logging.Logger
    services: Mapping[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)

    def service(self, name: str) -> Any:
        try:
            return self.services[name]
        except KeyError as exc:
            raise LookupError(f"Automation service {name!r} is not configured.") from exc
