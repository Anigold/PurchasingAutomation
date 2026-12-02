"""Inter-store transfers and conversion from an order."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ._values import Number, decimal_value, required_text
from .items import Item, _ItemWrapper
from .orders import Order


class TransferItem(_ItemWrapper):
    """An Item and the quantity being moved between stores."""

    __slots__ = ("_quantity",)

    def __init__(self, item: Item, quantity: Number) -> None:
        super().__init__(item)
        self.quantity = quantity

    @property
    def quantity(self) -> Decimal:
        return self._quantity

    @quantity.setter
    def quantity(self, value: Number) -> None:
        self._quantity = decimal_value(value, "Transfer quantity")

    def __repr__(self) -> str:
        return f"TransferItem(item={self.item!r}, quantity={self.quantity})"


@dataclass(slots=True)
class Transfer:
    transfer_items: list[TransferItem]
    origin: str
    destination: str
    transfer_date: str
    id: int | None = None

    def __post_init__(self) -> None:
        self.origin = required_text(self.origin, "Transfer origin")
        self.destination = required_text(self.destination, "Transfer destination")


def order_to_transfer(order: Order, *, origin: str, destination: str | None = None,
                      transfer_date: str | None = None) -> Transfer:
    """The caller supplies the origin; vendor names do not identify source stores."""
    return Transfer(
        transfer_items=[TransferItem(item=item.item, quantity=item.quantity) for item in order.items],
        origin=origin,
        destination=order.store if destination is None else destination,
        transfer_date=order.date if transfer_date is None else transfer_date,
    )
