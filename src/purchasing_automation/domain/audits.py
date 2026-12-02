"""Inventory audit snapshots; None and an explicit zero count are distinct."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ._values import Number, optional_decimal, required_text
from .items import Item, _ItemWrapper

AUDIT_TYPES = frozenset({"FULL", "PARTIAL"})


class AuditItem(_ItemWrapper):
    """An Item and an optional count, expressed in the Item's counting unit."""

    __slots__ = ("_on_hand",)

    def __init__(self, item: Item, on_hand: Number | None = None) -> None:
        super().__init__(item)
        self.on_hand = on_hand

    @property
    def item_name(self) -> str:
        return self.item.name

    @property
    def count_unit(self) -> str | None:
        return self.item.count_unit

    @property
    def on_hand(self) -> Decimal | None:
        return self._on_hand

    @on_hand.setter
    def on_hand(self, value: Number | None) -> None:
        self._on_hand = optional_decimal(value, "Audit quantity")

    def __repr__(self) -> str:
        return f"AuditItem(item={self.item!r}, on_hand={self.on_hand})"


@dataclass(slots=True)
class Audit:
    store: str
    date: str
    audit_type: str
    auditor: str
    items: list[AuditItem] = field(default_factory=list)
    id: int | None = None

    def __post_init__(self) -> None:
        self.store = required_text(self.store, "Audit store")
        self.audit_type = required_text(self.audit_type, "Audit type").upper()
        if self.audit_type not in AUDIT_TYPES:
            raise ValueError("Audit type must be FULL or PARTIAL.")
