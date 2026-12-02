"""File logging is configured at startup, without import-time filesystem writes."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from typing import Iterator

from .config import CLIConfig


@contextmanager
def configured_logging(config: CLIConfig) -> Iterator[logging.Logger]:
    assert config.log_file is not None
    config.log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("purchasing_automation")
    old_level, old_propagate = logger.level, logger.propagate
    handler = RotatingFileHandler(
        config.log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(config.log_level)
    logger.propagate = False
    try:
        yield logger
    finally:
        logger.removeHandler(handler)
        handler.close()
        logger.setLevel(old_level)
        logger.propagate = old_propagate
