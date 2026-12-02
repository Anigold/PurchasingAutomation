"""Operational work tasks, including vendor-order follow-ups."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ._values import required_text

ToDoKind = Literal["vendor_order", "custom"]


@dataclass(slots=True)
class ToDo:
    kind: ToDoKind
    title: str
    done: bool = False
    vendor: str | None = None
    store: str | None = None
    notes: str | None = None
    due_time: str | None = None
    due_at: str | None = None
    id: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in {"vendor_order", "custom"}:
            raise ValueError("Task kind must be vendor_order or custom.")
        self.title = required_text(self.title, "Task title")

    def key(self) -> tuple[str, str, str, str]:
        def canon(value: str | None) -> str:
            return (value or "").strip().casefold()

        # Vendor tasks merge by vendor/store; unrelated custom tasks need distinct keys.
        return (self.kind, canon(self.vendor), canon(self.store),
                canon(self.title) if self.kind == "custom" else "")
