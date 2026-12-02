"""Small value helpers shared by the domain models."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import TypeAlias

Number: TypeAlias = Decimal | int | float | str


def decimal_value(value: Number, field: str) -> Decimal:
    """Use decimal arithmetic while accepting values from legacy file adapters."""
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number.")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{field} must be a finite number.") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite number.")
    return result


def optional_decimal(value: Number | None, field: str) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return decimal_value(value, field)


def required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} cannot be empty.")
    return value.strip()
