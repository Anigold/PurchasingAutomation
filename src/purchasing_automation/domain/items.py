"""Catalog items and their store/vendor-specific information."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ._values import optional_decimal, required_text


@dataclass(slots=True)
class StoreItemInfo:
    store_name: str
    store_id: str
    par: Decimal | None = None
    on_hand: Decimal | None = None
    last_counted: str | None = None
    is_active: bool = True

    def __post_init__(self) -> None:
        self.par = optional_decimal(self.par, "Par")
        self.on_hand = optional_decimal(self.on_hand, "On hand")


@dataclass(slots=True)
class VendorItemInfo:
    vendor_id: str
    item_id: str
    sku: str
    order_unit: str
    vendor_name: str | None = None
    unit_size: Decimal | None = None
    last_price: Decimal | None = None
    last_ordered: str | None = None
    is_primary: bool = False
    is_orderable: bool = True
    is_active: bool = True

    def __post_init__(self) -> None:
        self.unit_size = optional_decimal(self.unit_size, "Unit size")
        self.last_price = optional_decimal(self.last_price, "Last price")


@dataclass(slots=True)
class Item:
    id: str
    name: str
    category: str | None = None
    subcategory: str | None = None
    count_unit: str | None = None
    store_info: list[StoreItemInfo] = field(default_factory=list)
    vendor_info: list[VendorItemInfo] = field(default_factory=list)
    is_active: bool = True
    is_inventoried: bool = True
    notes: str | None = None
    aliases: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.id = required_text(self.id, "Item ID")
        self.name = required_text(self.name, "Item name")
