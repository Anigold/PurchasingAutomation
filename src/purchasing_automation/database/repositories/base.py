"""Small shared persistence helpers. SQL identifiers come only from repository code."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...domain._values import Number, decimal_value, optional_decimal, required_text
from ..errors import DataIntegrityError, RecordNotFoundError

if TYPE_CHECKING:
    from ..session import Session


def decimal_text(value: Number, field: str) -> str:
    return str(decimal_value(value, field))


def optional_decimal_text(value: Number | None, field: str) -> str | None:
    number = optional_decimal(value, field)
    return None if number is None else str(number)


def flag(value: bool, field: str) -> int:
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean.")
    return int(value)


def record_id(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("Record ID must be a positive integer.")
    return value


def page(limit: int, offset: int) -> tuple[int, int]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ValueError("Limit must be an integer between 1 and 1000.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("Offset must be a nonnegative integer.")
    return limit, offset


class Repository:
    table: str
    integer_ids = False

    def __init__(self, session: Session) -> None:
        self.session = session

    def _key(self, value):
        return record_id(value) if self.integer_ids else required_text(value, "Record ID")

    def delete(self, key) -> bool:
        key = self._key(key)
        with self.session.write():
            deleted = self.session.execute(f"DELETE FROM {self.table} WHERE id = ?", (key,)).rowcount
        if self.table == "items":
            self.session._items.pop(key, None)
        return bool(deleted)

    def _save_header(self, key: int | None, values: dict) -> int:
        columns = ", ".join(values)
        if key is None:
            placeholders = ", ".join("?" for _ in values)
            return self.session.execute(
                f"INSERT INTO {self.table} ({columns}) VALUES ({placeholders})", tuple(values.values())
            ).lastrowid
        record_id(key)
        assignments = ", ".join(f"{column} = ?" for column in values)
        cursor = self.session.execute(f"UPDATE {self.table} SET {assignments} WHERE id = ?",
                                      (*values.values(), key))
        if cursor.rowcount == 0:
            raise RecordNotFoundError(f"No {self.table} record with ID {key}.")
        return key

    def _upsert(self, key: str, values: dict) -> None:
        columns = ", ".join(values)
        placeholders = ", ".join("?" for _ in values)
        assignments = ", ".join(f"{column} = excluded.{column}" for column in values)
        self.session.execute(
            f"INSERT INTO {self.table} (id, {columns}) VALUES (?, {placeholders}) "
            f"ON CONFLICT(id) DO UPDATE SET {assignments}", (key, *values.values()),
        )

    def _reference(self, table: str, name: str | None, *, optional: bool = False) -> str | None:
        if optional and name is None:
            return None
        name = required_text(name, f"{table.title()} name")
        row = self.session.execute(f"SELECT id FROM {table} WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise DataIntegrityError(f"Unknown {table} name {name!r}; save the master record first.")
        return row["id"]

    def _item(self, key: str):
        item = self.session.items.get(key)
        if item is None:
            raise DataIntegrityError(f"Unknown catalog Item {key!r}.")
        return item

    def _list_ids(self, where: list[str], parameters: list, *, limit: int, offset: int,
                  order: str = "id") -> list:
        clause = " WHERE " + " AND ".join(where) if where else ""
        rows = self.session.execute(
            f"SELECT id FROM {self.table}{clause} ORDER BY {order} LIMIT ? OFFSET ?",
            (*parameters, *page(limit, offset)),
        ).fetchall()
        return [row["id"] for row in rows]
