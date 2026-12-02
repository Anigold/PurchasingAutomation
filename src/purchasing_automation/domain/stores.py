"""Store identity and contact information."""

from __future__ import annotations

from dataclasses import dataclass, field

from ._values import required_text


@dataclass(slots=True)
class StoreContact:
    name: str
    title: str = ""
    email: str = ""
    phone: str = ""


@dataclass(slots=True)
class Store:
    name: str
    code: str = ""
    special_notes: str = ""
    address: str = ""
    phone_number: str = ""
    contacts: list[StoreContact] = field(default_factory=list)
    id: str | None = None
    is_active: bool = True

    def __post_init__(self) -> None:
        self.name = required_text(self.name, "Store name")
