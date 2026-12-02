"""Real SQLite integration tests: relationships, round trips, and transaction boundaries."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from purchasing_automation.database import (Database, DatabaseConfig, DatabaseConfigurationError,
                                           DatabaseError, DataIntegrityError, RecordNotFoundError)
from purchasing_automation.database.schema import MIGRATIONS
from purchasing_automation.domain import (Audit, AuditItem, ContactInfo, Item, Order, OrderItem,
                                         OrderingInfo, ScheduleEntry, Store, StoreContact, StoreItemInfo,
                                         ToDo, Transfer, TransferItem, Vendor, VendorItemInfo, order_to_transfer)


class DatabaseTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.file = self.root / "data/purchasing.sqlite3"
        self.database = Database(DatabaseConfig(file=self.file))

    def seed(self):
        self.bakery = Store("Bakery", id="BAKERY", code="BKY", address="400 Street",
                            special_notes="Commissary", phone_number="555-0100", contacts=[
                                StoreContact("Manager", "Director", "manager@example.com", "555-0101")])
        self.triphammer = Store("Triphammer", id="TRIPHAMMER", is_active=False)
        self.vendor = Vendor("Supplier", "SUPPLIER", order_format="csv", special_notes="Use account ID",
                             min_order_value="100.10", min_order_cases=5, internal_contacts=[
                                 ContactInfo("Buyer", title="Director", email="buyer@example.com", phone="555-0102")],
                             ordering=OrderingInfo(["email", "portal"], "orders@example.com", "https://example.com",
                                                   "555-0103", [ScheduleEntry("Monday", ["Tuesday", "Thursday"], "14:00"),
                                                                ScheduleEntry("Friday", ["Saturday"], "12:00")]),
                             store_ids={"BAKERY": "ACCT-1", "TRIPHAMMER": "ACCT-2"})
        self.item = Item("FLOUR", "Flour", category="Dry goods", subcategory="Baking", count_unit="lb",
                         store_info=[StoreItemInfo("Bakery", "BAKERY", "2.5", "0", "2026-12-02"),
                                     StoreItemInfo("Triphammer", "TRIPHAMMER", "", None, is_active=False)],
                         vendor_info=[VendorItemInfo("SUPPLIER", "FLOUR", "SKU-1", "bag", "Supplier",
                                                     "50", "28.9000", "2026-12-01", True),
                                      VendorItemInfo("SUPPLIER", "FLOUR", "SKU-2", "case", is_orderable=False)],
                         notes="Keep dry", aliases=["Bread flour", "High gluten"], is_inventoried=False)
        with self.database.session() as session:
            session.stores.save(self.bakery)
            session.stores.save(self.triphammer)
            session.vendors.save(self.vendor)
            session.items.save(self.item)

    def test_construction_has_no_io_and_schema_initialization_is_idempotent(self):
        self.assertFalse(self.file.parent.exists())
        self.database.initialize()
        self.assertTrue(self.file.is_file())
        self.seed()
        Database(DatabaseConfig(file=self.file)).initialize()
        status = self.database.status()
        self.assertEqual(status["Schema version"], len(MIGRATIONS))
        self.assertEqual((status["Stores"], status["Vendors"], status["Items"]), (2, 1, 1))
        with self.database.session() as session:
            self.assertEqual(session.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(session.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_all_catalog_fields_round_trip_after_reopening_database(self):
        self.seed()
        reopened = Database(DatabaseConfig(file=self.file))
        with reopened.session() as session:
            self.assertEqual(asdict(session.stores.get("BAKERY")), asdict(self.bakery))
            self.assertEqual(asdict(session.vendors.get("SUPPLIER")), asdict(self.vendor))
            self.assertEqual(asdict(session.items.get("FLOUR")), asdict(self.item))
            self.assertIsNone(session.items.get("MISSING"))
            self.assertIsNone(session.stores.get("MISSING"))
            self.assertIsNone(session.vendors.get("MISSING"))

    def test_operational_domains_round_trip_with_shared_items_and_distinct_counts(self):
        self.seed()
        order = Order("Triphammer", "Supplier", "2026-12-02", [
            OrderItem(self.item, "SKU-1", "0.1", "0.2"),
            OrderItem(self.item, "SKU-1", 2, 10, total_cost=0),
            OrderItem(self.item, "SKU-2", 3, "3.333", total_cost="10.00"),
        ])
        transfer = order_to_transfer(order, origin="Bakery")
        audit = Audit("Bakery", "2026-12-02", "FULL", "Manager",
                      [AuditItem(self.item, None), AuditItem(self.item, 0), AuditItem(self.item, "2.25")])
        task = ToDo("vendor_order", "Order flour", vendor="Supplier", store="Bakery", notes="Follow up",
                    due_time="14:00", due_at="2026-12-02T14:00:00", done=True)
        with self.database.session() as session:
            for repository, entity in [(session.orders, order), (session.transfers, transfer),
                                        (session.audits, audit), (session.tasks, task)]:
                self.assertEqual(repository.save(entity), entity.id)
        with self.database.session() as session:
            loaded = session.orders.get(order.id)
            moved, counted = session.transfers.get(transfer.id), session.audits.get(audit.id)
            self.assertEqual(loaded.total_cost, Decimal("10.02"))
            self.assertEqual([line.total_cost_override for line in loaded.items], [None, Decimal("0"), Decimal("10.00")])
            loaded.items[0].quantity = 2
            self.assertEqual(loaded.items[0].total_cost, Decimal("0.4"))
            loaded.items[1].quantity = 4
            self.assertEqual(loaded.items[1].total_cost, Decimal("0"))
            self.assertEqual([line.quantity for line in moved.transfer_items], [Decimal("0.1"), Decimal("2"), Decimal("3")])
            self.assertEqual([line.on_hand for line in counted.items], [None, Decimal("0"), Decimal("2.25")])
            canonical = session.items.get("FLOUR")
            for line in [*loaded.items, *moved.transfer_items, *counted.items]:
                self.assertIs(line.item, canonical)
            self.assertEqual(asdict(session.tasks.get(task.id)), asdict(task))
            custom = ToDo("custom", "Count freezer")
            session.tasks.save(custom)
            self.assertIsNone(session.tasks.get(custom.id).store)

    def test_aggregate_updates_replace_owned_rows_without_duplicates(self):
        self.seed()
        order = Order("Bakery", "Supplier", "2026-12-02", [OrderItem(self.item, "SKU-1", 1, 2)])
        with self.database.session() as session:
            first_id = session.orders.save(order)
            order.items = [OrderItem(self.item, "SKU-2", "2.5", 4)]
            self.assertEqual(session.orders.save(order), first_id)
            self.item.aliases = ["New alias"]
            self.item.store_info = []
            self.item.vendor_info = self.item.vendor_info[:1]
            session.items.save(self.item)
            self.vendor.ordering.schedule = [ScheduleEntry("Wednesday", ["Friday"], "10:00")]
            self.vendor.internal_contacts = []
            session.vendors.save(self.vendor)
            self.bakery.contacts = []
            session.stores.save(self.bakery)
        with self.database.session() as session:
            loaded = session.orders.get(first_id)
            self.assertEqual((len(loaded.items), loaded.items[0].sku, loaded.total_cost), (1, "SKU-2", Decimal("10.0")))
            self.assertEqual(asdict(session.items.get("FLOUR")), asdict(self.item))
            self.assertEqual(asdict(session.vendors.get("SUPPLIER")), asdict(self.vendor))
            self.assertEqual(session.stores.get("BAKERY").contacts, [])
            self.assertEqual(session.execute("SELECT COUNT(*) FROM vendor_delivery_days").fetchone()[0], 1)

    def test_failed_aggregate_update_restores_previous_rows_even_when_error_is_caught(self):
        self.seed()
        with self.database.session() as session:
            order = Order("Bakery", "Supplier", "2026-12-02", [OrderItem(self.item, "SKU", 1, 2)])
            key = session.orders.save(order)
            order.items.append(OrderItem(Item("MISSING", "Unknown"), "SKU", 1, 1))
            order.date = "2026-12-03"
            with self.assertRaises(DataIntegrityError):
                session.orders.save(order)
            stored = session.orders.get(key)
            self.assertEqual((stored.date, len(stored.items)), ("2026-12-02", 1))
            self.item.aliases = ["Should roll back"]
            self.item.vendor_info[0].item_id = "WRONG"
            with self.assertRaisesRegex(DataIntegrityError, "item_id"):
                session.items.save(self.item)
            self.assertEqual(session.items.get("FLOUR").aliases, ["Bread flour", "High gluten"])
            session.tasks.save(ToDo("custom", "Session still usable"))
        self.assertEqual(self.database.status()["Tasks"], 1)

    def test_catalog_saves_merge_into_the_sessions_existing_item_instance(self):
        self.seed()
        with self.database.session() as session:
            order = Order("Bakery", "Supplier", "", [OrderItem(self.item, "SKU", 1, 2)])
            session.orders.save(order)
            line = session.orders.get(order.id).items[0]
            replacement = Item("FLOUR", "Bread flour", count_unit="kg", aliases=["New alias"])
            session.items.save(replacement)
            self.assertIs(session.items.get("FLOUR"), line.item)
            self.assertEqual((line.name, line.item.count_unit, line.item.aliases), ("Bread flour", "kg", ["New alias"]))
            with self.assertRaises(DataIntegrityError):
                session.orders.save(Order("Missing", "Supplier", ""))
            self.assertIs(session.items.get("FLOUR"), line.item)
            # Changing an object's ID must not poison lookups under its previous ID.
            line.item.id = "NEW-FLOUR"
            session.items.save(line.item)
            self.assertEqual(session.items.get("FLOUR").id, "FLOUR")
            self.assertIs(session.items.get("NEW-FLOUR"), line.item)

    def test_transfer_audit_and_task_updates_and_deletes(self):
        self.seed()
        transfer = Transfer([TransferItem(self.item, "1.5")], "Bakery", "Triphammer", "2026-12-02")
        audit = Audit("Bakery", "2026-12-02", "PARTIAL", "Manager", [AuditItem(self.item, None)])
        task = ToDo("vendor_order", "Original", vendor="Supplier", store="Bakery")
        with self.database.session() as session:
            for repository, entity in [(session.transfers, transfer), (session.audits, audit), (session.tasks, task)]:
                repository.save(entity)
            transfer.transfer_items = [TransferItem(self.item, "-2.25")]
            transfer.origin, transfer.destination, transfer.transfer_date = "Triphammer", "Bakery", "2026-12-03"
            audit.items, audit.audit_type, audit.auditor = [AuditItem(self.item, 0)], "FULL", "Director"
            task.title, task.done, task.vendor, task.store = "Updated", True, None, None
            for repository, entity in [(session.transfers, transfer), (session.audits, audit), (session.tasks, task)]:
                self.assertEqual(repository.save(entity), entity.id)
        with self.database.session() as session:
            moved = session.transfers.get(transfer.id)
            self.assertEqual((moved.origin, moved.destination, moved.transfer_date, moved.transfer_items[0].quantity),
                             ("Triphammer", "Bakery", "2026-12-03", Decimal("-2.25")))
            counted = session.audits.get(audit.id)
            self.assertEqual((counted.audit_type, counted.auditor, counted.items[0].on_hand), ("FULL", "Director", Decimal("0")))
            self.assertEqual(asdict(session.tasks.get(task.id)), asdict(task))
            for repository, entity in [(session.transfers, transfer), (session.audits, audit), (session.tasks, task)]:
                self.assertTrue(repository.delete(entity.id))
                self.assertIsNone(repository.get(entity.id))
            for table in ["transfer_items", "audit_items"]:
                self.assertEqual(session.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_uncaught_failure_rolls_back_the_whole_session_and_restores_generated_ids(self):
        store = Store("Temporary")
        task = ToDo("custom", "Temporary task")
        with self.assertRaisesRegex(RuntimeError, "abort"):
            with self.database.session() as session:
                session.stores.save(store)
                session.tasks.save(task)
                raise RuntimeError("abort")
        self.assertIsNone(store.id)
        self.assertIsNone(task.id)
        self.assertEqual((self.database.status()["Stores"], self.database.status()["Tasks"]), (0, 0))
        with self.database.session() as session:
            session.stores.save(store)
            session.tasks.save(task)
        self.assertIsNotNone(store.id)

    def test_foreign_keys_prevent_orphans_and_master_deletion(self):
        self.seed()
        with self.database.session() as session:
            for entity in [Order("Missing store", "Supplier", ""), Order("Bakery", "Missing vendor", "")]:
                with self.assertRaises(DataIntegrityError):
                    session.orders.save(entity)
            unknown_source = Item("BAD", "Bad", vendor_info=[VendorItemInfo("MISSING", "BAD", "SKU", "case")])
            with self.assertRaises(DataIntegrityError):
                session.items.save(unknown_source)
            order = Order("Bakery", "Supplier", "", [OrderItem(self.item, "SKU", 1, 2)])
            session.orders.save(order)
            for repository, key in [(session.items, "FLOUR"), (session.stores, "BAKERY"), (session.vendors, "SUPPLIER")]:
                with self.assertRaises(DataIntegrityError):
                    repository.delete(key)
            self.assertTrue(session.orders.delete(order.id))
            self.assertFalse(session.orders.delete(order.id))
            self.assertEqual(session.execute("SELECT COUNT(*) FROM order_items").fetchone()[0], 0)
            self.assertTrue(session.items.delete("FLOUR"))
            self.assertEqual(session.execute("SELECT COUNT(*) FROM item_aliases").fetchone()[0], 0)
            self.assertTrue(session.vendors.delete("SUPPLIER"))
            self.assertTrue(session.stores.delete("BAKERY"))

    def test_saved_master_renames_keep_relationships_and_rehydrate_canonical_labels(self):
        self.seed()
        order = Order("Bakery", "Supplier", "", [OrderItem(self.item, "SKU", 1, 2)])
        with self.database.session() as session:
            session.orders.save(order)
            self.bakery.name, self.vendor.name, self.item.name = "Central Bakery", "New supplier", "Bread flour"
            session.stores.save(self.bakery)
            session.vendors.save(self.vendor)
            session.items.save(self.item)
        with self.database.session() as session:
            loaded = session.orders.get(order.id)
            self.assertEqual((loaded.store, loaded.vendor, loaded.items[0].name),
                             ("Central Bakery", "New supplier", "Bread flour"))

    def test_list_filters_paging_and_parameter_binding(self):
        self.seed()
        with self.database.session() as session:
            session.items.save(Item("SALT", "Salt", is_active=False))
            session.items.save(Item("SPECIAL", "O'Brien %_ flour"))
            self.assertEqual([i.id for i in session.items.list(search="Bread")], ["FLOUR"])
            self.assertEqual([i.id for i in session.items.list(search="%_")], ["SPECIAL"])
            self.assertEqual(session.items.list(search="' OR 1=1 --"), [])
            self.assertEqual(len(session.items.list(limit=1, offset=1)), 1)
            self.assertEqual(len(session.items.list(active_only=True)), 2)
            self.assertEqual([s.id for s in session.stores.list(active_only=True)], ["BAKERY"])
            self.assertEqual(len(session.vendors.list()), 1)
            session.orders.save(Order("Bakery", "Supplier", ""))
            session.orders.save(Order("Triphammer", "Supplier", ""))
            self.assertEqual(len(session.orders.list(store="bakery", vendor="supplier")), 1)
            self.assertEqual(session.orders.list(store="Unknown"), [])
            session.transfers.save(Transfer([], "Bakery", "Triphammer", ""))
            self.assertEqual(len(session.transfers.list(origin="Bakery", destination="Triphammer")), 1)
            session.audits.save(Audit("Bakery", "", "FULL", "Manager"))
            self.assertEqual(len(session.audits.list(store="Bakery")), 1)
            session.tasks.save(ToDo("custom", "Open", store="Bakery", vendor="Supplier"))
            session.tasks.save(ToDo("custom", "Done", done=True))
            self.assertEqual(len(session.tasks.list(done=False, store="Bakery", vendor="Supplier")), 1)
            self.assertEqual(len(session.tasks.list(done=True)), 1)
            for kwargs in [{"limit": 0}, {"limit": True}, {"limit": 1001}, {"offset": -1}, {"offset": False}]:
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    session.items.list(**kwargs)

    def test_missing_records_invalid_ids_and_closed_sessions(self):
        with self.database.session() as session:
            for repo in [session.orders, session.transfers, session.audits, session.tasks]:
                self.assertIsNone(repo.get(999))
                for key in [0, -1, True, "1"]:
                    with self.assertRaises(ValueError):
                        repo.get(key)
            with self.assertRaises(RecordNotFoundError):
                session.tasks.save(ToDo("custom", "Unknown", id=999))
            session.items.save(Item("FLOUR", "Flour"))
        with self.assertRaisesRegex(DatabaseError, "closed"):
            session.items.get("FLOUR")
        with self.assertRaisesRegex(DatabaseError, "closed"):
            session.tasks.list()

    def test_config_validation_and_invalid_edited_domain_values(self):
        for timeout in [0, -1, True, "5", float("inf"), float("nan")]:
            with self.subTest(timeout=timeout), self.assertRaises(DatabaseConfigurationError):
                DatabaseConfig(self.file, timeout_seconds=timeout)
        self.seed()
        self.item.store_info[0].par = "NaN"
        self.vendor.min_order_value = -1
        with self.database.session() as session:
            with self.assertRaises(ValueError):
                session.items.save(self.item)
            with self.assertRaises(ValueError):
                session.vendors.save(self.vendor)
            bad = Item("BAD", "Bad", is_active=2)
            with self.assertRaises(ValueError):
                session.items.save(bad)

    def test_decimal_text_preserves_high_precision_and_nulls(self):
        self.seed()
        precise = "0.12345678901234567890123456789"
        self.item.vendor_info[0].last_price = precise
        with self.database.session() as session:
            session.items.save(self.item)
        with self.database.session() as session:
            source = session.items.get("FLOUR").vendor_info[0]
            self.assertEqual(source.last_price, Decimal(precise))
            row = session.execute("SELECT last_price, typeof(last_price) FROM vendor_item_info WHERE position = 0").fetchone()
            self.assertEqual(tuple(row), (precise, "text"))

    def test_worker_threads_open_their_own_sessions(self):
        self.database.initialize()

        def work(number):
            with self.database.session() as session:
                return session.tasks.save(ToDo("custom", f"Task {number}"))

        with ThreadPoolExecutor(max_workers=3) as pool:
            keys = list(pool.map(work, range(6)))
        self.assertEqual(len(set(keys)), 6)
        self.assertEqual(self.database.status()["Tasks"], 6)

    def test_newer_schema_is_rejected_and_failed_migration_is_atomic(self):
        self.file.parent.mkdir()
        with sqlite3.connect(self.file) as connection:
            connection.execute("PRAGMA user_version = 999")
        with self.assertRaisesRegex(DatabaseError, "newer"):
            self.database.initialize()
        with sqlite3.connect(self.file) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 999)
            connection.execute("PRAGMA user_version = 0")
        with patch("purchasing_automation.database.schema.MIGRATIONS",
                   (("CREATE TABLE should_roll_back (id INTEGER)", "INVALID SQL"),)):
            with self.assertRaises(DatabaseError):
                self.database.initialize()
        with sqlite3.connect(self.file) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='should_roll_back'").fetchone())
        self.database.initialize()

    def test_future_migration_upgrades_existing_records_without_recreating_tables(self):
        with self.database.session() as session:
            task = ToDo("custom", "Preserved task")
            session.tasks.save(task)
        migrations = MIGRATIONS + (("ALTER TABLE tasks ADD COLUMN external_reference TEXT",),)
        with patch("purchasing_automation.database.schema.MIGRATIONS", migrations):
            upgraded = Database(self.file)
            upgraded.initialize()
            with upgraded.session() as session:
                self.assertEqual(session.execute("PRAGMA user_version").fetchone()[0], len(migrations))
                self.assertEqual(session.tasks.get(task.id).title, "Preserved task")
                self.assertIsNone(session.execute("SELECT external_reference FROM tasks").fetchone()[0])

    def test_database_runs_without_cli_logging_config_or_third_party_packages(self):
        script = textwrap.dedent('''
            import importlib.abc
            import sys
            from pathlib import Path
            class DenyInfrastructure(importlib.abc.MetaPathFinder):
                def find_spec(self, fullname, path=None, target=None):
                    blocked = ("purchasing_automation.cli", "purchasing_automation.logging",
                               "purchasing_automation.config", "purchasing_automation.application",
                               "prompt_toolkit", "selenium", "sqlalchemy")
                    if any(fullname == prefix or fullname.startswith(prefix + ".") for prefix in blocked):
                        raise ImportError("Storage imported infrastructure: " + fullname)
            sys.meta_path.insert(0, DenyInfrastructure())
            from purchasing_automation.database import Database
            from purchasing_automation.domain import Item
            database = Database(Path(sys.argv[1]))
            with database.session() as session:
                session.items.save(Item("FLOUR", "Flour"))
            with database.session() as session:
                assert session.items.get("FLOUR").name == "Flour"
        ''')
        result = subprocess.run([sys.executable, "-c", script, str(self.file)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
