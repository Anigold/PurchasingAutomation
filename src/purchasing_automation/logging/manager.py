"""Central logging lifecycle, file rotation, and display-independent console delivery."""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from uuid import uuid4

from .config import LoggingConfig

LOGGER_NAME = "purchasing_automation"


def get_logger(name: str) -> logging.Logger:
    """Get a named component logger without creating files or adding handlers."""
    if name != LOGGER_NAME and not name.startswith(LOGGER_NAME + "."):
        name = f"{LOGGER_NAME}.{name}"
    return logging.getLogger(name)


class _SessionFilter(logging.Filter):
    def __init__(self, session_id: str) -> None:
        super().__init__()
        self.session_id = session_id

    def filter(self, record: logging.LogRecord) -> bool:
        record.session_id = self.session_id
        return True


class _ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # File formatters may cache exception text on this same record. Console
        # messages stay concise; full tracebacks belong in the file.
        component = record.name.removeprefix(LOGGER_NAME + ".")
        return (f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<8} "
                f"{component}: {record.getMessage()}")


class _ConsoleHandler(logging.Handler):
    def __init__(self, publish: Callable[[str], None], level: str) -> None:
        super().__init__(level)
        self.publish = publish
        self.setFormatter(_ConsoleFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.publish(self.format(record))
        except Exception:
            self.handleError(record)


class LogManager:
    """Own the application's handlers for one session.

    Components use normal Python loggers. Independent consumers can subscribe
    to formatted messages without introducing a dependency on their interfaces.
    """

    _active: LogManager | None = None
    _lifecycle_lock = threading.RLock()

    def __init__(self, config: LoggingConfig) -> None:
        self.config = config
        self.logger = get_logger(LOGGER_NAME)
        self.session_id: str | None = None
        self.started = False
        self._handlers: list[logging.Handler] = []
        self._listeners: list[Callable[[str], None]] = []
        self._listener_lock = threading.RLock()
        self._previous_level = self.logger.level
        self._previous_propagate = self.logger.propagate

    def get_logger(self, name: str) -> logging.Logger:
        return get_logger(name)

    def start(self) -> LogManager:
        with self._lifecycle_lock:
            if self.started:
                return self
            if LogManager._active is not None:
                raise RuntimeError("Logging is already configured; reuse the active LogManager.")
            self.config.file.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                self.config.file,
                maxBytes=self.config.max_bytes,
                backupCount=self.config.backup_count,
                encoding="utf-8",
            )
            file_handler.setLevel(self.config.level)
            file_handler.setFormatter(logging.Formatter(
                "%(asctime)s %(levelname)-8s [%(session_id)s] %(name)s "
                "(%(filename)s:%(lineno)d): %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            ))
            self.session_id = uuid4().hex[:12]
            self._handlers = [file_handler]
            if self.config.console_enabled:
                self._handlers.append(_ConsoleHandler(self._publish, self.config.console_level))
            self._previous_level = self.logger.level
            self._previous_propagate = self.logger.propagate
            self.logger.setLevel(min(handler.level for handler in self._handlers))
            self.logger.propagate = False
            for handler in self._handlers:
                handler.addFilter(_SessionFilter(self.session_id))
                self.logger.addHandler(handler)
            self.started = True
            LogManager._active = self
            self.get_logger("session").info("Logging started")
            return self

    @contextmanager
    def subscribe(self, listener: Callable[[str], None]) -> Iterator[None]:
        """Subscribe for this scope. Delivery occurs on the logging caller's thread."""
        with self._listener_lock:
            self._listeners.append(listener)
        try:
            yield
        finally:
            with self._listener_lock:
                self._listeners.remove(listener)

    def _publish(self, message: str) -> None:
        with self._listener_lock:
            listeners = tuple(self._listeners)
        for listener in listeners:
            try:
                listener(message)
            except Exception:
                # A disconnected display must not prevent file logging or fail an automation.
                continue

    def tail(self, lines: int = 100) -> list[str]:
        self.flush()
        return read_log_tail(self.config.file, lines)

    def status(self) -> dict[str, object]:
        """Report logging state for any consumer, without presentation dependencies."""
        return {
            "File": self.config.file,
            "File level": self.config.level,
            "Console enabled": self.config.console_enabled,
            "Console level": self.config.console_level,
            "Rotation size (bytes)": self.config.max_bytes,
            "Rotated backups": self.config.backup_count,
            "Session": self.session_id,
            "Active": self.started,
        }

    def flush(self) -> None:
        for handler in self._handlers:
            handler.flush()

    def close(self) -> None:
        with self._lifecycle_lock:
            if not self.started:
                return
            self.get_logger("session").info("Logging stopped")
            for handler in self._handlers:
                self.logger.removeHandler(handler)
                handler.close()
            self._handlers.clear()
            self.logger.setLevel(self._previous_level)
            self.logger.propagate = self._previous_propagate
            self.started = False
            LogManager._active = None

    def __enter__(self) -> LogManager:
        return self.start()

    def __exit__(self, *_: object) -> None:
        self.close()


def read_log_tail(path: Path, lines: int = 100) -> list[str]:
    """Read the current file with bounded memory; rotated backups remain on disk."""
    if type(lines) is not int or not 1 <= lines <= 1000:
        raise ValueError("Log line count must be between 1 and 1000.")
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            return [line.rstrip("\r\n") for line in deque(stream, maxlen=lines)]
    except FileNotFoundError:
        return []


@contextmanager
def configured_logging(config: LoggingConfig) -> Iterator[logging.Logger]:
    """Compatibility helper for callers that only need a configured file logger."""
    with LogManager(config) as manager:
        yield manager.logger
