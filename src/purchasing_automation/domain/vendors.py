"""Vendors, ordering methods, schedules, and order minimums."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from ._values import Number, decimal_value, required_text


@dataclass(slots=True)
class ContactInfo:
    name: str
    title: str = ""
    email: str = ""
    phone: str = ""


@dataclass(slots=True)
class ScheduleEntry:
    order_day: str
    delivery_days: list[str] = field(default_factory=list)
    cutoff_time: str = ""


@dataclass(slots=True)
class OrderingInfo:
    method: list[str] = field(default_factory=list)
    email: str = ""
    portal_url: str = ""
    phone_number: str = ""
    schedule: list[ScheduleEntry] = field(default_factory=list)


@dataclass(slots=True)
class Vendor:
    name: str
    id: str
    order_format: str = ""
    special_notes: str = ""
    min_order_value: Decimal = Decimal("0")
    min_order_cases: int = 0
    internal_contacts: list[ContactInfo] = field(default_factory=list)
    ordering: OrderingInfo = field(default_factory=OrderingInfo)
    store_ids: dict[str, str] = field(default_factory=dict)
    is_active: bool = True

    def __post_init__(self) -> None:
        self.name = required_text(self.name, "Vendor name")
        self.id = required_text(self.id, "Vendor ID")
        self.min_order_value = decimal_value(self.min_order_value, "Minimum order value")
        if self.min_order_value < 0:
            raise ValueError("Minimum order value cannot be negative.")
        if type(self.min_order_cases) is not int or self.min_order_cases < 0:
            raise ValueError("Minimum order cases must be a nonnegative integer.")

    def minimums_met(self, *, value: Number, cases: Number = 0) -> bool:
        """Report minimums without preventing the application from placing an order."""
        return (decimal_value(value, "Order value") >= self.min_order_value
                and decimal_value(cases, "Order cases") >= self.min_order_cases)
