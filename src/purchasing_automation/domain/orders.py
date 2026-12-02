"""Orders, line amounts, and a cross-store order quantity matrix."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from ._values import Number, decimal_value, optional_decimal, required_text


class OrderItem:
    """A line with a live calculated total or an explicit vendor-supplied amount.

    An explicit zero is a real override. Set total_cost to None to restore the
    quantity-times-price calculation after applying an override.
    """

    __slots__ = ("sku", "name", "_quantity", "_cost_per", "_total_override")

    def __init__(self, sku: str, name: str, quantity: Number, cost_per: Number,
                 total_cost: Number | None = None) -> None:
        self.sku = sku
        self.name = required_text(name, "Order item name")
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

    def __repr__(self) -> str:
        return (f"OrderItem(sku={self.sku!r}, name={self.name!r}, quantity={self.quantity}, "
                f"cost_per={self.cost_per}, total_cost={self.total_cost})")


@dataclass(slots=True)
class Order:
    store: str
    vendor: str
    date: str
    items: list[OrderItem] = field(default_factory=list)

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
        """Combine compatible purchase quantities for one vendor by item name/store."""
        orders = list(orders)
        if not orders:
            raise ValueError("No orders to combine.")
        if len({order.vendor.casefold() for order in orders}) != 1:
            raise ValueError("Combined orders must belong to one vendor.")
        stores = sorted({order.store for order in orders})
        quantities: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        for order in orders:
            for item in order.items:
                quantities[item.name][order.store] += item.quantity
        return CombinedOrdersData(
            headers=["Item Name", *stores],
            rows=[[name, *(values.get(store, Decimal("0")) for store in stores)]
                  for name, values in sorted(quantities.items())],
        )
