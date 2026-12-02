"""Master data and its owned contacts, schedules, sources, and store quantities."""

from __future__ import annotations

from dataclasses import fields
from uuid import uuid4

from ...domain import (ContactInfo, Item, OrderingInfo, ScheduleEntry, Store, StoreContact,
                       StoreItemInfo, Vendor, VendorItemInfo)
from ...domain._values import required_text
from ..errors import DataIntegrityError
from .base import Repository, decimal_text, flag, optional_decimal_text


class StoreRepository(Repository):
    table = "stores"

    def save(self, store: Store) -> str:
        key = uuid4().hex if store.id is None else required_text(store.id, "Store ID")
        with self.session.write():
            self._upsert(key, {"name": required_text(store.name, "Store name"), "code": store.code,
                               "special_notes": store.special_notes, "address": store.address,
                               "phone_number": store.phone_number, "is_active": flag(store.is_active, "Active")})
            self.session.execute("DELETE FROM store_contacts WHERE store_id = ?", (key,))
            for position, contact in enumerate(store.contacts):
                self.session.execute("INSERT INTO store_contacts VALUES (?, ?, ?, ?, ?, ?)",
                                     (key, position, contact.name, contact.title, contact.email, contact.phone))
        self.session.assign_id(store, key)
        return key

    def get(self, key: str) -> Store | None:
        key = self._key(key)
        row = self.session.execute("SELECT * FROM stores WHERE id = ?", (key,)).fetchone()
        if row is None:
            return None
        contacts = [StoreContact(name=r["name"], title=r["title"], email=r["email"], phone=r["phone"])
                    for r in self.session.execute(
                        "SELECT * FROM store_contacts WHERE store_id = ? ORDER BY position", (key,))]
        return Store(id=row["id"], name=row["name"], code=row["code"], special_notes=row["special_notes"],
                     address=row["address"], phone_number=row["phone_number"], contacts=contacts,
                     is_active=bool(row["is_active"]))

    def list(self, *, active_only: bool = False, limit: int = 100, offset: int = 0) -> list[Store]:
        keys = self._list_ids(["is_active = 1"] if active_only else [], [],
                              limit=limit, offset=offset, order="name, id")
        return [self.get(key) for key in keys]


class VendorRepository(Repository):
    table = "vendors"

    def save(self, vendor: Vendor) -> str:
        key = required_text(vendor.id, "Vendor ID")
        # Re-run the domain's numeric/minimum validation after possible field edits.
        checked = Vendor(vendor.name, key, min_order_value=vendor.min_order_value,
                         min_order_cases=vendor.min_order_cases)
        with self.session.write():
            self._upsert(key, {"name": checked.name, "order_format": vendor.order_format,
                               "special_notes": vendor.special_notes,
                               "min_order_value": decimal_text(checked.min_order_value, "Minimum value"),
                               "min_order_cases": checked.min_order_cases,
                               "ordering_email": vendor.ordering.email,
                               "ordering_portal_url": vendor.ordering.portal_url,
                               "ordering_phone": vendor.ordering.phone_number,
                               "is_active": flag(vendor.is_active, "Active")})
            for table in ("vendor_contacts", "vendor_ordering_methods", "vendor_schedules", "vendor_store_accounts"):
                self.session.execute(f"DELETE FROM {table} WHERE vendor_id = ?", (key,))
            for position, contact in enumerate(vendor.internal_contacts):
                self.session.execute("INSERT INTO vendor_contacts VALUES (?, ?, ?, ?, ?, ?)",
                                     (key, position, contact.name, contact.title, contact.email, contact.phone))
            for position, method in enumerate(vendor.ordering.method):
                self.session.execute("INSERT INTO vendor_ordering_methods VALUES (?, ?, ?)",
                                     (key, position, method))
            for position, entry in enumerate(vendor.ordering.schedule):
                self.session.execute("INSERT INTO vendor_schedules VALUES (?, ?, ?, ?)",
                                     (key, position, entry.order_day, entry.cutoff_time))
                for day_position, day in enumerate(entry.delivery_days):
                    self.session.execute("INSERT INTO vendor_delivery_days VALUES (?, ?, ?, ?)",
                                         (key, position, day_position, day))
            for store_id, account in vendor.store_ids.items():
                self.session.execute("INSERT INTO vendor_store_accounts VALUES (?, ?, ?)",
                                     (key, store_id, account))
        return key

    def get(self, key: str) -> Vendor | None:
        key = self._key(key)
        row = self.session.execute("SELECT * FROM vendors WHERE id = ?", (key,)).fetchone()
        if row is None:
            return None
        contacts = [ContactInfo(name=r["name"], title=r["title"], email=r["email"], phone=r["phone"])
                    for r in self.session.execute(
                        "SELECT * FROM vendor_contacts WHERE vendor_id = ? ORDER BY position", (key,))]
        methods = [r["method"] for r in self.session.execute(
            "SELECT method FROM vendor_ordering_methods WHERE vendor_id = ? ORDER BY position", (key,))]
        schedule = []
        for entry in self.session.execute(
                "SELECT * FROM vendor_schedules WHERE vendor_id = ? ORDER BY position", (key,)):
            days = [r["day"] for r in self.session.execute(
                "SELECT day FROM vendor_delivery_days WHERE vendor_id = ? AND schedule_position = ? ORDER BY position",
                (key, entry["position"]))]
            schedule.append(ScheduleEntry(entry["order_day"], days, entry["cutoff_time"]))
        accounts = {r["store_id"]: r["account_id"] for r in self.session.execute(
            "SELECT store_id, account_id FROM vendor_store_accounts WHERE vendor_id = ? ORDER BY store_id", (key,))}
        return Vendor(name=row["name"], id=row["id"], order_format=row["order_format"],
                      special_notes=row["special_notes"], min_order_value=row["min_order_value"],
                      min_order_cases=row["min_order_cases"], internal_contacts=contacts,
                      ordering=OrderingInfo(methods, row["ordering_email"], row["ordering_portal_url"],
                                            row["ordering_phone"], schedule),
                      store_ids=accounts, is_active=bool(row["is_active"]))

    def list(self, *, active_only: bool = False, limit: int = 100, offset: int = 0) -> list[Vendor]:
        keys = self._list_ids(["is_active = 1"] if active_only else [], [],
                              limit=limit, offset=offset, order="name, id")
        return [self.get(key) for key in keys]


class ItemRepository(Repository):
    table = "items"

    def save(self, item: Item) -> str:
        key = required_text(item.id, "Item ID")
        with self.session.write():
            self._upsert(key, {"name": required_text(item.name, "Item name"), "category": item.category,
                               "subcategory": item.subcategory, "count_unit": item.count_unit,
                               "is_active": flag(item.is_active, "Active"),
                               "is_inventoried": flag(item.is_inventoried, "Inventoried"), "notes": item.notes})
            for table in ("item_aliases", "store_item_info", "vendor_item_info"):
                self.session.execute(f"DELETE FROM {table} WHERE item_id = ?", (key,))
            for position, alias in enumerate(item.aliases):
                self.session.execute("INSERT INTO item_aliases VALUES (?, ?, ?)", (key, position, alias))
            for position, info in enumerate(item.store_info):
                self.session.execute("INSERT INTO store_item_info VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                     (key, info.store_id, position, info.store_name,
                                      optional_decimal_text(info.par, "Par"), optional_decimal_text(info.on_hand, "On hand"),
                                      info.last_counted, flag(info.is_active, "Active")))
            for position, info in enumerate(item.vendor_info):
                if info.item_id != key:
                    raise DataIntegrityError("Vendor source item_id must match its catalog Item ID.")
                self.session.execute("INSERT INTO vendor_item_info VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                     (key, position, info.vendor_id, info.sku, info.order_unit, info.vendor_name,
                                      optional_decimal_text(info.unit_size, "Unit size"),
                                      optional_decimal_text(info.last_price, "Last price"), info.last_ordered,
                                      flag(info.is_primary, "Primary"), flag(info.is_orderable, "Orderable"),
                                      flag(info.is_active, "Active")))
        cached = self.session._items.get(key)
        if cached is not None and cached is not item and cached.id == key:
            # Merge saved catalog data without breaking already loaded line references.
            for field in fields(Item):
                setattr(cached, field.name, getattr(item, field.name))
        else:
            self.session._items[key] = item
        return key

    def get(self, key: str) -> Item | None:
        key = self._key(key)
        # Check session lifetime even when the identity map already contains it.
        if not self.session._active:
            self.session.execute("SELECT 1")
        if key in self.session._items and self.session._items[key].id == key:
            return self.session._items[key]
        row = self.session.execute("SELECT * FROM items WHERE id = ?", (key,)).fetchone()
        if row is None:
            return None
        stores = [StoreItemInfo(store_name=r["store_name"], store_id=r["store_id"], par=r["par"],
                                on_hand=r["on_hand"], last_counted=r["last_counted"], is_active=bool(r["is_active"]))
                  for r in self.session.execute("SELECT * FROM store_item_info WHERE item_id = ? ORDER BY position", (key,))]
        vendors = [VendorItemInfo(vendor_id=r["vendor_id"], item_id=key, sku=r["sku"], order_unit=r["order_unit"],
                                  vendor_name=r["vendor_name"], unit_size=r["unit_size"], last_price=r["last_price"],
                                  last_ordered=r["last_ordered"], is_primary=bool(r["is_primary"]),
                                  is_orderable=bool(r["is_orderable"]), is_active=bool(r["is_active"]))
                   for r in self.session.execute("SELECT * FROM vendor_item_info WHERE item_id = ? ORDER BY position", (key,))]
        aliases = [r["alias"] for r in self.session.execute(
            "SELECT alias FROM item_aliases WHERE item_id = ? ORDER BY position", (key,))]
        item = Item(id=row["id"], name=row["name"], category=row["category"], subcategory=row["subcategory"],
                    count_unit=row["count_unit"], store_info=stores, vendor_info=vendors,
                    is_active=bool(row["is_active"]), is_inventoried=bool(row["is_inventoried"]),
                    notes=row["notes"], aliases=aliases)
        self.session._items[key] = item
        return item

    def list(self, *, search: str | None = None, active_only: bool = False,
             limit: int = 100, offset: int = 0) -> list[Item]:
        where, parameters = [], []
        if active_only:
            where.append("is_active = 1")
        if search is not None:
            where.append("(instr(lower(name), lower(?)) > 0 OR instr(lower(id), lower(?)) > 0 "
                         "OR EXISTS (SELECT 1 FROM item_aliases a WHERE a.item_id = items.id "
                         "AND instr(lower(a.alias), lower(?)) > 0))")
            parameters.extend([search] * 3)
        keys = self._list_ids(where, parameters, limit=limit, offset=offset, order="name COLLATE NOCASE, id")
        return [self.get(key) for key in keys]

