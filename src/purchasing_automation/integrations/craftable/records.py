"""Source records contain visible Craftable data, never invented remote identities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
from typing import Literal, Mapping


def name_key(value: str) -> str:
    return " ".join(value.split()).casefold()


def text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonblank string.")
    return value.strip()


def number(value: object, field: str) -> Decimal:
    """Read US-formatted quantities/currency without passing through float."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be a number.")
    if isinstance(value, (int, float, Decimal)):
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError(f"{field} must be a finite number.")
        return result
    raw = str(value).strip().replace("$", "").strip()
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1].strip()
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?|[+-]?\.\d+", raw):
        raise ValueError(f"{field} is not a valid number: {value!r}.")
    try:
        result = Decimal(raw.replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a finite number.") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite number.")
    return result


def order_date(value: object) -> str:
    value = text(value, "Order date")
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Unrecognized order date {value!r}; use YYYY-MM-DD, YYYYMMDD, or MM/DD/YYYY.")


@dataclass(frozen=True, slots=True)
class OrderLineData:
    name: str
    sku: str
    quantity: Decimal
    price: Decimal
    extended_price: Decimal | None = None
    pack_size: str | None = None

    @classmethod
    def from_mapping(cls, row: Mapping) -> OrderLineData:
        if not isinstance(row, Mapping):
            raise ValueError("Each order line must be an object.")
        sku = row.get("sku", "")
        if not isinstance(sku, str):
            raise ValueError("Vendor SKU must be text so leading zeroes are preserved.")
        pack = row.get("pack_size")
        if pack is not None and not isinstance(pack, str):
            raise ValueError("Pack size must be text or null.")
        if pack is not None:
            pack = pack.strip() or None
        total = row.get("extended_price")
        return cls(name=text(row.get("name"), "Item name"), sku=sku.strip(),
                   quantity=number(row.get("quantity"), "Quantity"), price=number(row.get("price"), "Price"),
                   extended_price=None if total is None else number(total, "Line total"),
                   pack_size=pack)

    def to_mapping(self) -> dict:
        return {"name": self.name, "sku": self.sku, "quantity": str(self.quantity), "price": str(self.price),
                "extended_price": None if self.extended_price is None else str(self.extended_price),
                "pack_size": self.pack_size}


@dataclass(frozen=True, slots=True)
class OrderData:
    store: str
    vendor: str
    date: str
    items: tuple[OrderLineData, ...]

    @classmethod
    def from_mapping(cls, data: Mapping) -> OrderData:
        if not isinstance(data, Mapping):
            raise ValueError("Each order must be an object.")
        rows = data.get("items")
        if not isinstance(rows, list):
            raise ValueError("Order items must be an array.")
        return cls(store=text(data.get("store"), "Store"), vendor=text(data.get("vendor"), "Vendor"),
                   date=order_date(data.get("date")), items=tuple(OrderLineData.from_mapping(row) for row in rows))

    def to_mapping(self) -> dict:
        return {"store": self.store, "vendor": self.vendor, "date": self.date,
                "items": [line.to_mapping() for line in self.items]}


@dataclass(frozen=True, slots=True)
class DownloadResult:
    store: str
    vendor: str = ""
    status: Literal["ready", "empty", "failed"] = "ready"
    order: OrderData | None = None
    message: str = ""

    def __post_init__(self) -> None:
        if self.status not in {"ready", "empty", "failed"}:
            raise ValueError("Invalid download status.")
        if self.status == "ready" and self.order is None:
            raise ValueError("A ready download must contain an order.")
