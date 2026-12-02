"""Inventory audit snapshots; None and an explicit zero count are distinct."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ._values import optional_decimal, required_text

AUDIT_TYPES = frozenset({"FULL", "PARTIAL"})


@dataclass(slots=True)
class AuditItem:
    item_name: str
    count_unit: str
    on_hand: Decimal | None = None

    def __post_init__(self) -> None:
        self.item_name = required_text(self.item_name, "Audit item name")
        self.on_hand = optional_decimal(self.on_hand, "Audit quantity")


@dataclass(slots=True)
class Audit:
    store: str
    date: str
    audit_type: str
    auditor: str
    items: list[AuditItem] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.store = required_text(self.store, "Audit store")
        self.audit_type = required_text(self.audit_type, "Audit type").upper()
        if self.audit_type not in AUDIT_TYPES:
            raise ValueError("Audit type must be FULL or PARTIAL.")
