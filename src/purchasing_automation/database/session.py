"""A unit of work with repositories and a shared catalog Item identity map."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from ..domain import Item
from .errors import DatabaseError, DataIntegrityError
from .repositories.catalog import ItemRepository, StoreRepository, VendorRepository
from .repositories.operations import AuditRepository, OrderRepository, TaskRepository, TransferRepository
from .repositories.imports import OrderImportRepository


class Session:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._active = True
        self._savepoint = 0
        self._items: dict[str, Item] = {}
        self._assigned_ids: list[tuple[object, object, object]] = []
        self.stores = StoreRepository(self)
        self.vendors = VendorRepository(self)
        self.items = ItemRepository(self)
        self.orders = OrderRepository(self)
        self.order_imports = OrderImportRepository(self)
        self.transfers = TransferRepository(self)
        self.audits = AuditRepository(self)
        self.tasks = TaskRepository(self)

    def execute(self, sql: str, parameters: tuple = ()) -> sqlite3.Cursor:
        if not self._active:
            raise DatabaseError("This database session is closed.")
        return self._connection.execute(sql, parameters)

    @contextmanager
    def write(self) -> Iterator[None]:
        """A failed aggregate save can be caught without retaining partial changes."""
        self._savepoint += 1
        name = f"aggregate_{self._savepoint}"
        cached_items = self._items.copy()
        self.execute(f"SAVEPOINT {name}")
        try:
            yield
            self.execute(f"RELEASE SAVEPOINT {name}")
        except BaseException as exc:
            self.execute(f"ROLLBACK TO SAVEPOINT {name}")
            self.execute(f"RELEASE SAVEPOINT {name}")
            self._items = cached_items
            if isinstance(exc, sqlite3.IntegrityError):
                raise DataIntegrityError(str(exc)) from exc
            if isinstance(exc, sqlite3.Error):
                raise DatabaseError(str(exc)) from exc
            raise

    def counts(self) -> dict[str, int]:
        return {name.title(): self.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
                for name in ("stores", "vendors", "items", "orders", "transfers", "audits", "tasks")}

    def assign_id(self, entity, key) -> None:
        if entity.id is None:
            self._assigned_ids.append((entity, None, key))
        entity.id = key

    def _restore_ids(self) -> None:
        for entity, previous, assigned in reversed(self._assigned_ids):
            if entity.id == assigned:
                entity.id = previous

