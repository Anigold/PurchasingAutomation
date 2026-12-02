"""Interchangeable live/file sources use the same small retrieval contract."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
from typing import Iterable, Protocol, Sequence

from .records import DownloadResult, OrderData, name_key


class OrderSource(Protocol):
    def store_names(self) -> list[str]: ...

    def download_orders(self, stores: Sequence[str], vendors: Sequence[str]) -> Iterable[DownloadResult]: ...


class JsonOrderSource:
    """Replay captured source data without credentials, Selenium, or a browser."""

    def __init__(self, file: Path) -> None:
        self.file = file

    def _rows(self) -> list[dict]:
        with self.file.open(encoding="utf-8") as stream:
            data = json.load(stream, parse_float=Decimal)
        if not isinstance(data, dict) or not isinstance(data.get("orders"), list):
            raise ValueError("Expected a JSON object containing an 'orders' array.")
        rows = data["orders"]
        if any(not isinstance(row, dict) for row in rows):
            raise ValueError("Each entry in 'orders' must be an object.")
        return rows

    def store_names(self) -> list[str]:
        return list(dict.fromkeys(str(row.get("store", "")) for row in self._rows()))

    def download_orders(self, stores: Sequence[str], vendors: Sequence[str]) -> Iterable[DownloadResult]:
        rows = self._rows()
        store_filter, vendor_filter = {name_key(s) for s in stores}, {name_key(v) for v in vendors}
        pairs = Counter((name_key(str(row.get("store", ""))), name_key(str(row.get("vendor", "")))) for row in rows)
        found: set[tuple[str, str]] = set()
        for row in rows:
            store, vendor = str(row.get("store", "")), str(row.get("vendor", ""))
            pair = name_key(store), name_key(vendor)
            if (store_filter and pair[0] not in store_filter) or (vendor_filter and pair[1] not in vendor_filter):
                continue
            found.add(pair)
            try:
                if pairs[pair] != 1:
                    raise ValueError("The snapshot contains multiple orders for this Store + Vendor.")
                order = OrderData.from_mapping(row)
                yield DownloadResult(order.store, order.vendor, order=order)
            except ValueError as exc:
                yield DownloadResult(store, vendor, "failed", message=str(exc))
        for store in stores:
            if vendors:
                for vendor in vendors:
                    if (name_key(store), name_key(vendor)) not in found:
                        yield DownloadResult(store, vendor, "empty", message="No matching current order.")
            elif not any(s == name_key(store) for s, _ in found):
                yield DownloadResult(store, status="empty", message="No current orders.")
