"""Inter-store transfers and conversion from an order."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ._values import decimal_value, required_text
from .orders import Order


@dataclass(slots=True)
class TransferItem:
    name: str
    quantity: Decimal

    def __post_init__(self) -> None:
        self.name = required_text(self.name, "Transfer item name")
        self.quantity = decimal_value(self.quantity, "Transfer quantity")


@dataclass(slots=True)
class Transfer:
    transfer_items: list[TransferItem]
    origin: str
    destination: str
    transfer_date: str

    def __post_init__(self) -> None:
        self.origin = required_text(self.origin, "Transfer origin")
        self.destination = required_text(self.destination, "Transfer destination")


def order_to_transfer(order: Order, *, origin: str, destination: str | None = None,
                      transfer_date: str | None = None) -> Transfer:
    """The caller supplies the origin; vendor names do not identify source stores."""
    return Transfer(
        transfer_items=[TransferItem(name=item.name, quantity=item.quantity) for item in order.items],
        origin=origin,
        destination=order.store if destination is None else destination,
        transfer_date=order.date if transfer_date is None else transfer_date,
    )
