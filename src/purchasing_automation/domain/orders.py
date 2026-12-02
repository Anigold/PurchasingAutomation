"""Orders, line amounts, and a cross-store order quantity matrix."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from ._values import Number, decimal_value, optional_decimal, required_text
from .items import Item, _ItemWrapper


class OrderItem(_ItemWrapper):
    """An Item plus a vendor SKU, quantity, and calculated or explicit amount.

    An explicit zero is a real override. Set total_cost to None to restore the
    quantity-times-price calculation after applying an override.
    """

    __slots__ = ("sku", "pack_size", "_quantity", "_cost_per", "_total_override")

    def __init__(self, item: Item, sku: str, quantity: Number, cost_per: Number,
                 total_cost: Number | None = None, pack_size: str | None = None) -> None:
        super().__init__(item)
        self.sku = sku
        self.pack_size = pack_size
        self.quantity = quantity
        self.cost_per = cost_per
        self.total_cost = total_cost

    @property
    def quantity(self) -> Decimal:
        return self._quantity

    @quantity.setter
    def quantity(self, value: Number) -> None:
        self._quantity = decimal_value(value, "Order quantity")

    @property
    def cost_per(self) -> Decimal:
        return self._cost_per

    @cost_per.setter
    def cost_per(self, value: Number) -> None:
        self._cost_per = decimal_value(value, "Unit cost")

    @property
    def total_cost(self) -> Decimal:
        if self._total_override is not None:
            return self._total_override
        return self.quantity * self.cost_per

    @total_cost.setter
    def total_cost(self, value: Number | None) -> None:
        self._total_override = optional_decimal(value, "Line total")

    @property
    def total_cost_override(self) -> Decimal | None:
        """The source-supplied amount, or None when pricing is calculated."""
        return self._total_override

    def __repr__(self) -> str:
        return (f"OrderItem(item={self.item!r}, sku={self.sku!r}, quantity={self.quantity}, "
                f"cost_per={self.cost_per}, total_cost={self.total_cost})")


@dataclass(slots=True)
class Order:
    store: str
    vendor: str
    date: str
    items: list[OrderItem] = field(default_factory=list)
    id: int | None = None

    def __post_init__(self) -> None:
        self.store = required_text(self.store, "Order store")
        self.vendor = required_text(self.vendor, "Order vendor")

    @property
    def total_cost(self) -> Decimal:
        return sum((item.total_cost for item in self.items), Decimal("0"))

    @property
    def total_quantity(self) -> Decimal:
        return sum((item.quantity for item in self.items), Decimal("0"))


@dataclass(slots=True)
class CombinedOrdersData:
    headers: list[str]
    rows: list[list[str | Decimal]]


class OrderCombiner:
    @staticmethod
    def combine(orders: Iterable[Order]) -> CombinedOrdersData:
        """Combine compatible purchase quantities for one vendor by item ID/store."""
        orders = list(orders)
        if not orders:
            raise ValueError("No orders to combine.")
        if len({order.vendor.casefold() for order in orders}) != 1:
            raise ValueError("Combined orders must belong to one vendor.")
        stores = sorted({order.store for order in orders})
        names: dict[str, str] = {}
        quantities: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        for order in orders:
            for item in order.items:
                if item.item_id in names and names[item.item_id] != item.name:
                    raise ValueError("Items with the same ID must have the same name.")
                names[item.item_id] = item.name
                quantities[item.item_id][order.store] += item.quantity
        return CombinedOrdersData(
            headers=["Item Name", *stores],
            rows=[[names[item_id], *(quantities[item_id].get(store, Decimal("0")) for store in stores)]
                  for item_id in sorted(quantities, key=lambda key: (names[key], key))],
        )
