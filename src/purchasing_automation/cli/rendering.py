"""Render structured results for either terminal panels or ordinary stdout."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, is_dataclass
from typing import Any

from prompt_toolkit.utils import get_cwidth

from .result import CommandResult, TableData


@dataclass(frozen=True, slots=True)
class RenderPlan:
    console: str = ""
    details: str | None = None  # None keeps the existing panel; "" clears it.
    title: str = "Details"
    replace_details: bool = True


class ResultRenderer:
    def render(self, result: CommandResult) -> RenderPlan:
        body = self._body(result)
        console = result.summary
        details = None
        if result.target in {"console", "both"}:
            console = self._join(console, body)
        if result.target in {"side", "both"} and result.kind != "empty":
            details = body
        return RenderPlan(console, details, result.title, result.replace_side_panel)

    def plain_text(self, result: CommandResult) -> str:
        plan = self.render(result)
        if result.target == "both":
            return plan.console
        return self._join(plan.console, plan.details or "")

    def _body(self, result: CommandResult) -> str:
        if result.kind == "empty":
            return ""
        if result.kind == "error":
            return f"Error: {result.payload}"
        if result.kind == "text":
            return str(result.payload)
        if result.kind == "table":
            return self._table(result.payload)
        if result.kind == "list":
            return "\n".join(f"{index}. {self._value(item)}"
                             for index, item in enumerate(result.payload, 1)) or "(no results)"
        obj = result.payload
        if is_dataclass(obj) and not isinstance(obj, type):
            obj = asdict(obj)
        if isinstance(obj, Mapping):
            if not obj:
                return "(empty)"
            width = max(get_cwidth(str(key)) for key in obj)
            return "\n".join(
                f"{self._pad(str(key), width)} : {self._value(value)}"
                for key, value in obj.items()
            )
        return self._value(obj)

    def _table(self, table: TableData) -> str:
        # Multiline cells would break row alignment; display their line breaks inline.
        cells = [[self._value(cell).replace("\n", " / ") for cell in row] for row in table.rows]
        columns = [column.replace("\n", " ") for column in table.columns]
        widths = [max(get_cwidth(column), *(get_cwidth(row[index]) for row in cells))
                  if cells else get_cwidth(column) for index, column in enumerate(columns)]

        def row_text(row: list[str]) -> str:
            return " | ".join(self._pad(cell, width) for cell, width in zip(row, widths)).rstrip()

        lines = [row_text(columns), "-+-".join("-" * width for width in widths)]
        lines.extend(row_text(row) for row in cells)
        if not cells:
            lines.append("(no results)")
        return "\n".join(lines)

    @staticmethod
    def _value(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, (list, tuple)):
            return ", ".join(str(item) for item in value)
        return str(value)

    @staticmethod
    def _pad(value: str, width: int) -> str:
        return value + " " * max(0, width - get_cwidth(value))

    @staticmethod
    def _join(left: str, right: str) -> str:
        return "\n".join(part for part in (left, right) if part)
