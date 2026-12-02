"""Resolve visible Craftable names/SKUs to stable, locally generated catalog IDs."""

from __future__ import annotations

from uuid import uuid4

from ..domain import Item, Store, StoreItemInfo, Vendor, VendorItemInfo
from ..integrations.craftable.records import OrderLineData, name_key


def all_records(repository):
    """Read all local records, including catalogs larger than a repository page."""
    offset = 0
    while True:
        batch = repository.list(limit=1000, offset=offset)
        yield from batch
        if len(batch) < 1000:
            return
        offset += len(batch)


def named_record(repository, name: str):
    matches = [record for record in all_records(repository) if name_key(record.name) == name_key(name)]
    if len(matches) > 1:
        raise ValueError(f"Multiple local records match {name!r}; resolve the duplicate names first.")
    return matches[0] if matches else None


class CatalogResolver:
    def __init__(self, session, store: Store, vendor: Vendor, *, create_items: bool) -> None:
        self.store, self.vendor = store, vendor
        self.create_items = create_items
        self.items = list(all_records(session.items))
        self.changed: dict[str, Item] = {}
        self.created: set[str] = set()

    def resolve(self, line: OrderLineData, date: str) -> Item:
        by_sku = [item for item in self.items if line.sku and any(
            source.vendor_id == self.vendor.id and source.sku == line.sku for source in item.vendor_info)]
        by_name = [item for item in self.items if name_key(line.name) in {
            name_key(item.name), *(name_key(alias) for alias in item.aliases)}]
        if len(by_sku) > 1:
            raise ValueError(f"Vendor SKU {line.sku!r} matches multiple catalog items.")
        if by_sku:
            item = by_sku[0]
            if by_name and all(candidate.id != item.id for candidate in by_name):
                raise ValueError(f"SKU and name identify different items for {line.name!r}.")
        elif len(by_name) > 1:
            raise ValueError(f"Item name {line.name!r} is ambiguous; add a unique vendor SKU mapping.")
        elif by_name:
            item = by_name[0]
        elif self.create_items:
            item = Item(uuid4().hex, line.name)
            self.items.append(item)
            self.created.add(item.id)
            self.changed[item.id] = item
        else:
            raise ValueError(f"Unknown catalog item {line.name!r}. Add it to the catalog or use --create-items.")

        if name_key(line.name) not in {name_key(item.name), *(name_key(alias) for alias in item.aliases)}:
            item.aliases.append(line.name)
            self.changed[item.id] = item
        if not any(info.store_id == self.store.id for info in item.store_info):
            item.store_info.append(StoreItemInfo(self.store.name, self.store.id))
            self.changed[item.id] = item
        if line.sku and not any(info.vendor_id == self.vendor.id and info.sku == line.sku
                                for info in item.vendor_info):
            # The order page supplies pack text, not a reliable purchase/counting
            # conversion. Preserve pack text on the line and leave order_unit unknown.
            item.vendor_info.append(VendorItemInfo(
                self.vendor.id, item.id, line.sku, "", vendor_name=self.vendor.name,
                last_price=line.price, last_ordered=date))
            self.changed[item.id] = item
        return item
