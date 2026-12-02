"""Download, resolve, and atomically save current Craftable orders.

Each Store + Vendor pair owns one synchronized order. IDs are generated locally
on first import and reused on later runs, even when the displayed date changes.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
from typing import Sequence
from uuid import uuid4

from ..database import Database
from ..domain import Order, OrderItem, Store, Vendor
from ..integrations.craftable import JsonOrderSource, OrderData, OrderSource
from ..integrations.craftable.records import name_key, text
from .catalog import CatalogResolver, named_record

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SyncResult:
    store: str
    vendor: str
    status: str
    message: str = ""
    order_id: int | None = None
    created_items: int = 0
    snapshot: Path | None = None


@dataclass(slots=True)
class SyncReport:
    results: list[SyncResult] = field(default_factory=list)
    dry_run: bool = False

    @property
    def exit_code(self) -> int:
        return int(any(result.status == "failed" for result in self.results))

    @property
    def summary(self) -> str:
        counts = Counter(result.status for result in self.results)
        detail = ", ".join(f"{value} {key.replace('_', ' ')}" for key, value in sorted(counts.items()))
        prefix = "Craftable dry run" if self.dry_run else "Craftable order sync"
        return f"{prefix}: {detail or 'no orders'}."


def _unique_names(values: Sequence[str]) -> list[str]:
    return list({name_key(text(value, "Filter name")): value.strip() for value in values}.values())


def _order_values(order: Order) -> tuple:
    return (order.date, tuple((line.item_id, line.sku, line.quantity, line.cost_per,
                              line.total_cost_override, line.pack_size) for line in order.items))


class CraftableSynchronization:
    def __init__(self, database: Database, source: OrderSource, snapshot_directory: Path) -> None:
        self.database = database
        self.source = source
        self.snapshot_directory = snapshot_directory

    def store_names(self) -> list[str]:
        return self.source.store_names()

    def sync_orders(self, *, stores: Sequence[str] = (), vendors: Sequence[str] = (),
                    from_file: Path | None = None, create_items: bool = False,
                    dry_run: bool = False) -> SyncReport:
        source = JsonOrderSource(from_file) if from_file is not None else self.source
        stores = _unique_names(stores or source.store_names())
        vendors = _unique_names(vendors)
        if not stores:
            raise ValueError("No stores were selected or found in the source.")
        allowed_stores = {name_key(value) for value in stores}
        allowed_vendors = {name_key(value) for value in vendors}
        report = SyncReport(dry_run=dry_run)
        logger.info("Starting Craftable order sync (stores=%s, vendors=%s, dry_run=%s)", stores, vendors, dry_run)
        seen: set[tuple[str, str]] = set()
        downloads = iter(source.download_orders(stores, vendors))
        try:
            for downloaded in downloads:
                if downloaded.status != "ready":
                    log = logger.error if downloaded.status == "failed" else logger.info
                    log("Craftable %s/%s: %s. %s", downloaded.store, downloaded.vendor,
                        downloaded.status, downloaded.message)
                    report.results.append(SyncResult(downloaded.store, downloaded.vendor, downloaded.status,
                                                     downloaded.message))
                    continue
                snapshot = None
                try:
                    # Validate an adapter's data before opening a transaction.
                    data = OrderData.from_mapping(downloaded.order.to_mapping())
                    pair = name_key(data.store), name_key(data.vendor)
                    if pair[0] not in allowed_stores or (allowed_vendors and pair[1] not in allowed_vendors):
                        raise ValueError("Source returned an order outside the requested filters.")
                    if pair in seen:
                        raise ValueError("Source returned a second order for the same Store + Vendor.")
                    seen.add(pair)
                    if not dry_run and from_file is None:
                        snapshot = self._save_snapshot(data)
                    result = self._import_order(data, create_items=create_items, dry_run=dry_run, snapshot=snapshot)
                    report.results.append(result)
                    logger.info("Craftable %s/%s: %s", data.store, data.vendor, result.status)
                except Exception as exc:
                    logger.exception("Craftable import failed for %s/%s", downloaded.store, downloaded.vendor)
                    report.results.append(SyncResult(downloaded.store, downloaded.vendor, "failed", str(exc),
                                                     snapshot=snapshot))
        except Exception as exc:
            logger.exception("Craftable retrieval failed")
            report.results.append(SyncResult("Craftable", "", "failed", str(exc)))
        finally:
            # Closing a partially consumed generator also closes its browser session.
            close = getattr(downloads, "close", None)
            if close is not None:
                close()
        logger.info(report.summary)
        return report

    def _save_snapshot(self, data: OrderData) -> Path:
        self.snapshot_directory.mkdir(parents=True, exist_ok=True)
        target = self.snapshot_directory / f"order-{uuid4().hex}.json"
        temporary = target.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"orders": [data.to_mapping()]}, indent=2) + "\n", encoding="utf-8")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def _import_order(self, data: OrderData, *, create_items: bool, dry_run: bool,
                      snapshot: Path | None) -> SyncResult:
        with self.database.session() as session:
            store = named_record(session.stores, data.store)
            vendor = named_record(session.vendors, data.vendor)
            new_store, new_vendor = store is None, vendor is None
            store = store or Store(data.store, id=uuid4().hex)
            vendor = vendor or Vendor(data.vendor, uuid4().hex)
            catalog = CatalogResolver(session, store, vendor, create_items=create_items)
            lines = [OrderItem(catalog.resolve(line, data.date), line.sku, line.quantity, line.price,
                               total_cost=line.extended_price, pack_size=line.pack_size) for line in data.items]
            previous = session.order_imports.get_order("craftable", store.name, vendor.name)
            order = Order(store.name, vendor.name, data.date, lines, id=previous.id if previous else None)
            order_changed = previous is None or _order_values(previous) != _order_values(order)
            changed = order_changed or bool(catalog.changed)
            status = "created" if previous is None else "updated" if changed else "unchanged"
            if dry_run:
                status = "would_create" if previous is None else "would_update" if changed else "unchanged"
            elif changed:
                if new_store:
                    session.stores.save(store)
                if new_vendor:
                    session.vendors.save(vendor)
                for item in catalog.changed.values():
                    session.items.save(item)
                if order_changed:
                    session.orders.save(order)
                session.order_imports.bind("craftable", order)
            note = f"{len(lines)} line(s); {len(catalog.created)} new catalog item(s)."
            if catalog.created:
                note += " Counting units and purchase conversions need catalog setup."
            result = SyncResult(store.name, vendor.name, status, note, order.id, len(catalog.created), snapshot)
        # Report success only after the session has committed.
        return result
