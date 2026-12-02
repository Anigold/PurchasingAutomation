"""Results describe content and presentation, without touching a terminal."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Literal, Sequence

DisplayTarget = Literal["console", "side", "both", "none"]
PayloadKind = Literal["empty", "text", "list", "table", "object", "error"]


@dataclass(frozen=True, slots=True)
class TableData:
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]

    def __post_init__(self) -> None:
        if not self.columns:
            raise ValueError("A table needs at least one column.")
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("Every table row must match the number of columns.")


@dataclass(frozen=True, slots=True)
class CommandResult:
    kind: PayloadKind = "empty"
    payload: Any = None
    target: DisplayTarget = "console"
    title: str = "Details"
    summary: str = ""
    replace_side_panel: bool = True
    exit_code: int = 0
    exit_requested: bool = False
    clear_target: Literal["console", "side", "both"] | None = None

    def __post_init__(self) -> None:
        if self.kind not in {"empty", "text", "list", "table", "object", "error"}:
            raise ValueError(f"Unknown result kind: {self.kind}")
        if self.target not in {"console", "side", "both", "none"}:
            raise ValueError(f"Unknown display target: {self.target}")
        if self.kind == "table" and not isinstance(self.payload, TableData):
            raise TypeError("Use CommandResult.table() to construct table results.")

    @classmethod
    def text(cls, text: str, *, target: DisplayTarget = "console", title: str = "Details",
             summary: str = "") -> CommandResult:
        return cls(kind="text", payload=text, target=target, title=title, summary=summary)

    @classmethod
    def error(cls, message: str, *, exit_code: int = 1) -> CommandResult:
        return cls(kind="error", payload=message, exit_code=exit_code)

    @classmethod
    def list(cls, items: Iterable[Any], *, target: DisplayTarget = "side", title: str = "Results",
             summary: str = "") -> CommandResult:
        return cls(kind="list", payload=tuple(items), target=target, title=title, summary=summary)

    @classmethod
    def table(cls, *, columns: Sequence[str], rows: Iterable[Sequence[Any]],
              target: DisplayTarget = "side", title: str = "Table", summary: str = "") -> CommandResult:
        table = TableData(tuple(columns), tuple(tuple(row) for row in rows))
        return cls(kind="table", payload=table, target=target, title=title, summary=summary)

    @classmethod
    def object(cls, obj: Any, *, target: DisplayTarget = "side", title: str = "Details",
               summary: str = "") -> CommandResult:
        return cls(kind="object", payload=obj, target=target, title=title, summary=summary)
