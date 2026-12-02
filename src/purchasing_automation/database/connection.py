"""Database lifecycle and short-lived transactional sessions."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import Iterator

from .config import DatabaseConfig
from .errors import DatabaseError, DataIntegrityError
from .schema import migrate
from .session import Session


class Database:
    """Constructing a database performs no I/O; each session owns its connection.

    The service can be passed to worker threads. Open a session on the thread
    that will use it; sessions and their domain objects are not thread-shared.
    """

    def __init__(self, config: DatabaseConfig | Path) -> None:
        if not isinstance(config, (DatabaseConfig, Path)):
            raise TypeError("Database requires a DatabaseConfig or pathlib.Path.")
        self.config = DatabaseConfig(file=config) if isinstance(config, Path) else config
        self._lock = Lock()
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.config.file, timeout=self.config.timeout_seconds,
                                     isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
        except BaseException:
            connection.close()
            raise
        return connection

    def initialize(self) -> None:
        with self._lock:
            if self._initialized:
                return
            self.config.file.parent.mkdir(parents=True, exist_ok=True)
            try:
                connection = self._connect()
                try:
                    connection.execute("PRAGMA journal_mode = WAL")
                    migrate(connection)
                finally:
                    connection.close()
            except sqlite3.Error as exc:
                raise DatabaseError(f"Could not initialize database: {exc}") from exc
            self._initialized = True

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Commit on normal exit, roll back on failure, and always close."""
        self.initialize()
        connection = None
        session = None
        try:
            connection = self._connect()
            connection.execute("BEGIN")
            session = Session(connection)
            yield session
            connection.commit()
        except sqlite3.IntegrityError as exc:
            raise DataIntegrityError(str(exc)) from exc
        except sqlite3.Error as exc:
            raise DatabaseError(str(exc)) from exc
        finally:
            if session is not None:
                session._active = False
            if connection is not None:
                try:
                    if connection.in_transaction:
                        connection.rollback()
                        if session is not None:
                            session._restore_ids()
                finally:
                    connection.close()

    def status(self) -> dict[str, object]:
        with self.session() as session:
            return {"File": self.config.file,
                    "Schema version": session.execute("PRAGMA user_version").fetchone()[0],
                    **session.counts()}

