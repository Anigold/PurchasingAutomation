"""Exercise the real workflow and SQLite, using source data instead of an account."""

from __future__ import annotations

from decimal import Decimal
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import textwrap
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from contextlib import redirect_stderr, redirect_stdout

from purchasing_automation.__main__ import main
from purchasing_automation.application import create_services
from purchasing_automation.config import ConfigurationError, load_config
from purchasing_automation.database import Database
from purchasing_automation.database.repositories.imports import OrderImportRepository
from purchasing_automation.database.schema import MIGRATIONS
from purchasing_automation.domain import Item, Order, OrderItem, Store, Vendor, VendorItemInfo
from purchasing_automation.integrations.craftable import DownloadResult, JsonOrderSource, OrderData
from purchasing_automation.integrations.craftable.records import number
from purchasing_automation.orchestration import CraftableSynchronization


def source_order(**changes):
    data = {"store": "Triphammer", "vendor": "Supplier", "date": "12/02/2026", "items": [
        {"name": "Flour", "sku": "000123", "pack_size": "1/50 LB", "quantity": "1.5",
         "price": "$28.90", "extended_price": "$43.35"}]}
    data.update(changes)
    return data


class FakeSource:
    def __init__(self, orders):
        self.orders = orders
        self.closed = False

    def store_names(self):
        return list(dict.fromkeys(order["store"] for order in self.orders))

    def download_orders(self, stores, vendors):
        try:
            for raw in self.orders:
                data = OrderData.from_mapping(raw)
                yield DownloadResult(data.store, data.vendor, order=data)
        finally:
            self.closed = True


class SynchronizationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.database = Database(self.root / "purchasing.sqlite3")
        self.snapshots = self.root / "snapshots"

    def workflow(self, *orders):
        self.source = FakeSource(orders or [source_order()])
        return CraftableSynchronization(self.database, self.source, self.snapshots)

    def seed_catalog(self, *, sources=True):
        with self.database.session() as session:
            session.stores.save(Store("Triphammer", id="TRIPHAMMER"))
            session.vendors.save(Vendor("Supplier", "SUPPLIER", special_notes="Keep local notes"))
            item = Item("FLOUR", "Flour", count_unit="lb", category="Baking")
            if sources:
                item.vendor_info.append(VendorItemInfo("SUPPLIER", "FLOUR", "000123", "bag", unit_size="50"))
            session.items.save(item)

    def test_bootstrap_creates_local_ids_and_preserves_raw_pack_and_exact_values(self):
        report = self.workflow().sync_orders(create_items=True)
        self.assertEqual(report.exit_code, 0)
        row = report.results[0]
        self.assertEqual((row.status, row.created_items), ("created", 1))
        self.assertTrue(self.source.closed)
        with self.database.session() as session:
            order = session.orders.get(row.order_id)
            item = order.items[0].item
            self.assertEqual(order.date, "2026-12-02")
            self.assertEqual(order.total_cost, Decimal("43.35"))
            self.assertEqual(order.items[0].pack_size, "1/50 LB")
            self.assertEqual(order.items[0].sku, "000123")
            self.assertEqual(len(item.id), 32)
            self.assertIsNone(item.count_unit)
            self.assertIsNone(item.store_info[0].on_hand)
            self.assertEqual(item.vendor_info[0].order_unit, "")
            self.assertIsNone(item.vendor_info[0].unit_size)
            self.assertEqual(session.order_imports.get_order("craftable", "triphammer", "supplier").id, order.id)
        snapshot = json.loads(row.snapshot.read_text())
        self.assertEqual(snapshot["orders"][0]["items"][0]["quantity"], "1.5")
        self.assertNotIn("password", row.snapshot.read_text())

    def test_repeat_run_reuses_ids_and_updates_the_current_pair_even_when_date_changes(self):
        workflow = self.workflow()
        first = workflow.sync_orders(create_items=True).results[0]
        second = workflow.sync_orders().results[0]
        self.assertEqual((second.status, second.order_id), ("unchanged", first.order_id))
        changed = source_order(date="2026-12-03")
        changed["items"][0].update(quantity="2", extended_price="57.80")
        third = self.workflow(changed).sync_orders().results[0]
        self.assertEqual((third.status, third.order_id), ("updated", first.order_id))
        with self.database.session() as session:
            self.assertEqual(session.counts()["Orders"], 1)
            self.assertEqual(session.counts()["Items"], 1)
            self.assertEqual(session.orders.get(first.order_id).total_cost, Decimal("57.80"))

    def test_dry_run_validates_with_no_master_order_binding_or_snapshot_writes(self):
        report = self.workflow().sync_orders(create_items=True, dry_run=True)
        self.assertEqual(report.results[0].status, "would_create")
        self.assertEqual(sum(self.database.status()[name] for name in ("Stores", "Vendors", "Items", "Orders")), 0)
        self.assertFalse(self.snapshots.exists())
        with self.database.session() as session:
            self.assertEqual(session.execute("SELECT count(*) FROM order_imports").fetchone()[0], 0)

    def test_dry_run_does_not_modify_existing_line_quantities_or_catalog_aliases(self):
        first = self.workflow().sync_orders(create_items=True).results[0]
        data = source_order()
        data["items"][0].update(name="Renamed Flour", quantity="2", extended_price="57.80")
        row = self.workflow(data).sync_orders(dry_run=True).results[0]
        self.assertEqual(row.status, "would_update")
        with self.database.session() as session:
            saved = session.orders.get(first.order_id)
            self.assertEqual(saved.items[0].quantity, Decimal("1.5"))
            self.assertEqual(saved.items[0].item.aliases, [])

    def test_unknown_item_fails_without_leaving_automatically_created_master_records(self):
        row = self.workflow().sync_orders().results[0]
        self.assertEqual(row.status, "failed")
        self.assertIn("--create-items", row.message)
        self.assertEqual(self.database.status()["Stores"], 0)
        self.assertEqual(self.database.status()["Vendors"], 0)
        self.assertEqual(self.database.status()["Items"], 0)
        self.assertIsNotNone(row.snapshot)

    def test_existing_catalog_units_sources_and_local_vendor_settings_are_preserved(self):
        self.seed_catalog()
        data = source_order()
        data["items"][0]["name"] = "New Flour Label"
        row = self.workflow(data).sync_orders().results[0]
        self.assertEqual(row.status, "created")
        with self.database.session() as session:
            item = session.orders.get(row.order_id).items[0].item
            self.assertEqual(item.id, "FLOUR")
            self.assertEqual((item.count_unit, item.category), ("lb", "Baking"))
            self.assertEqual((item.vendor_info[0].order_unit, item.vendor_info[0].unit_size), ("bag", Decimal(50)))
            self.assertIn("New Flour Label", item.aliases)
            self.assertEqual(session.vendors.get("SUPPLIER").special_notes, "Keep local notes")

    def test_alias_matching_adds_a_new_vendor_sku_without_changing_item_identity(self):
        self.seed_catalog(sources=False)
        with self.database.session() as session:
            item = session.items.get("FLOUR")
            item.aliases.append("Bread Flour")
            session.items.save(item)
        data = source_order()
        data["items"][0]["name"] = "  bread   flour  "
        row = self.workflow(data).sync_orders().results[0]
        with self.database.session() as session:
            self.assertEqual(session.orders.get(row.order_id).items[0].item_id, "FLOUR")
            self.assertEqual(session.items.get("FLOUR").vendor_info[0].sku, "000123")

    def test_ambiguous_names_and_conflicting_vendor_skus_fail_without_merging_items(self):
        self.seed_catalog(sources=False)
        with self.database.session() as session:
            session.items.save(Item("OTHER", "Flour"))
        report = self.workflow().sync_orders(create_items=True)
        self.assertEqual(report.exit_code, 1)
        self.assertIn("ambiguous", report.results[0].message)
        with self.database.session() as session:
            for key in ("FLOUR", "OTHER"):
                item = session.items.get(key)
                item.vendor_info.append(VendorItemInfo("SUPPLIER", key, "000123", "bag"))
                session.items.save(item)
        self.assertIn("multiple catalog items", self.workflow().sync_orders().results[0].message)
        self.assertEqual(self.database.status()["Orders"], 0)

    def test_sku_and_name_conflict_requires_catalog_resolution(self):
        self.seed_catalog()
        with self.database.session() as session:
            session.items.save(Item("OTHER", "Sugar"))
        data = source_order()
        data["items"][0]["name"] = "Sugar"
        row = self.workflow(data).sync_orders().results[0]
        self.assertEqual(row.status, "failed")
        self.assertIn("different items", row.message)

    def test_failed_order_rolls_back_all_writes_and_other_stores_still_commit(self):
        original_bind = OrderImportRepository.bind

        def bind(repository, source, order):
            if order.store == "Triphammer":
                raise RuntimeError("Simulated failure after saving lines")
            return original_bind(repository, source, order)

        with patch.object(OrderImportRepository, "bind", bind):
            report = self.workflow(source_order(), source_order(store="Bakery")).sync_orders(create_items=True)
        self.assertEqual([row.status for row in report.results], ["failed", "created"])
        self.assertEqual(report.exit_code, 1)
        with self.database.session() as session:
            self.assertEqual([store.name for store in session.stores.list()], ["Bakery"])
            self.assertEqual(session.counts()["Orders"], 1)
            self.assertEqual(session.counts()["Items"], 1)
            self.assertEqual(session.order_imports.get_order("craftable", "Bakery", "Supplier").id,
                             report.results[1].order_id)

    def test_failed_refresh_preserves_previous_complete_order(self):
        first = self.workflow().sync_orders(create_items=True).results[0]
        data = source_order()
        data["items"].append({"name": "Unknown", "sku": "", "quantity": "1", "price": "2"})
        row = self.workflow(data).sync_orders().results[0]
        self.assertEqual(row.status, "failed")
        with self.database.session() as session:
            saved = session.orders.get(first.order_id)
            self.assertEqual(len(saved.items), 1)
            self.assertEqual(saved.total_cost, Decimal("43.35"))

    def test_manual_orders_are_not_claimed_or_overwritten(self):
        self.seed_catalog()
        with self.database.session() as session:
            manual = Order("Triphammer", "Supplier", "2026-12-02", [OrderItem(session.items.get("FLOUR"), "manual", 9, 1)])
            session.orders.save(manual)
        imported = self.workflow().sync_orders().results[0]
        self.assertNotEqual(imported.order_id, manual.id)
        with self.database.session() as session:
            self.assertEqual(session.orders.get(manual.id).items[0].quantity, Decimal(9))

    def test_deleting_imported_order_cleans_up_binding_and_allows_a_new_import(self):
        row = self.workflow().sync_orders(create_items=True).results[0]
        with self.database.session() as session:
            session.orders.delete(row.order_id)
            self.assertIsNone(session.order_imports.get_order("craftable", "Triphammer", "Supplier"))
        next_row = self.workflow().sync_orders().results[0]
        self.assertEqual(next_row.status, "created")
        self.assertNotEqual(next_row.order_id, row.order_id)

    def test_reading_a_large_catalog_does_not_truncate_matches_at_default_page_size(self):
        self.seed_catalog(sources=False)
        with self.database.session() as session:
            for index in range(1005):
                session.items.save(Item(f"ITEM-{index}", f"A {index:04d}"))
        row = self.workflow().sync_orders().results[0]
        with self.database.session() as session:
            self.assertEqual(session.orders.get(row.order_id).items[0].item_id, "FLOUR")

    def test_source_cannot_write_orders_outside_selected_scope(self):
        report = self.workflow().sync_orders(stores=["Bakery"], create_items=True)
        self.assertEqual(report.results[0].status, "failed")
        self.assertEqual(self.database.status()["Orders"], 0)

    def test_snapshot_replay_needs_no_credentials_and_does_not_create_more_snapshots(self):
        workflow = self.workflow()
        captured = workflow.sync_orders(create_items=True).results[0]
        with patch.dict("os.environ", {}, clear=True):
            replay = workflow.sync_orders(from_file=captured.snapshot)
        self.assertEqual(replay.results[0].status, "unchanged")
        self.assertEqual(len(list(self.snapshots.iterdir())), 1)

    def test_zero_source_total_is_preserved_instead_of_recalculated(self):
        data = source_order()
        data["items"][0]["extended_price"] = "0"
        row = self.workflow(data).sync_orders(create_items=True).results[0]
        with self.database.session() as session:
            self.assertEqual(session.orders.get(row.order_id).total_cost, Decimal(0))

    def test_headless_workflow_replay_is_independent_of_cli_and_selenium(self):
        file = self.root / "orders.json"
        file.write_text(json.dumps({"orders": [source_order()]}), encoding="utf-8")
        script = textwrap.dedent('''
            import importlib.abc
            import sys
            from pathlib import Path
            class BlockUI(importlib.abc.MetaPathFinder):
                def find_spec(self, fullname, path=None, target=None):
                    if fullname.startswith(("selenium", "prompt_toolkit", "purchasing_automation.cli")):
                        raise ImportError("Workflow imported a presentation/browser dependency: " + fullname)
            sys.meta_path.insert(0, BlockUI())
            from purchasing_automation.database import Database
            from purchasing_automation.integrations.craftable import JsonOrderSource
            from purchasing_automation.orchestration import CraftableSynchronization
            source_file = Path(sys.argv[1])
            workflow = CraftableSynchronization(Database(source_file.parent / "isolated.sqlite3"),
                                               JsonOrderSource(source_file), source_file.parent / "captures")
            report = workflow.sync_orders(from_file=source_file, create_items=True)
            assert report.exit_code == 0
            assert report.results[0].status == "created"
        ''')
        completed = subprocess.run([sys.executable, "-c", script, str(file)], capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)


class TemporaryFileTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def file(self, rows):
        path = self.root / "orders.json"
        path.write_text(json.dumps({"orders": rows}), encoding="utf-8")
        return path


class SourceFileTests(TemporaryFileTests):

    def test_duplicate_pairs_are_rejected_before_either_record_is_imported(self):
        file = self.file([source_order(), source_order(store="TRIPHAMMER", vendor="supplier")])
        workflow = CraftableSynchronization(Database(self.root / "db.sqlite3"), JsonOrderSource(file), self.root / "snapshots")
        report = workflow.sync_orders(from_file=file, create_items=True)
        self.assertEqual([row.status for row in report.results], ["failed", "failed"])
        self.assertEqual(workflow.database.status()["Orders"], 0)

    def test_malformed_rows_fail_individually_and_filters_report_missing_orders(self):
        data = source_order()
        data["items"][0]["quantity"] = "not a quantity"
        source = JsonOrderSource(self.file([data, source_order(store="Bakery")]))
        rows = list(source.download_orders(["Triphammer", "Bakery", "Downtown"], ["Supplier"]))
        self.assertEqual([row.status for row in rows], ["failed", "ready", "empty"])
        self.assertEqual(len(list(source.download_orders(["Bakery"], ["Other Supplier"]))), 1)

    def test_numeric_and_date_validation_do_not_silently_change_bad_data(self):
        self.assertEqual(number("$1,234.50", "Price"), Decimal("1234.50"))
        self.assertEqual(number("(2.50)", "Price"), Decimal("-2.50"))
        self.assertEqual(number(Decimal("1E-7"), "Quantity"), Decimal("0.0000001"))
        for value in [True, None, "NaN", "Infinity", "1,2", "", "1/2"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                number(value, "Quantity")
        for changed in [source_order(date="wrong"), source_order(items=[{"name": "Flour", "sku": 123}])]:
            with self.assertRaises(ValueError):
                OrderData.from_mapping(changed)


class ConfigurationAndCommandTests(TemporaryFileTests):
    def config_file(self, extra=""):
        path = self.root / "purchasing.toml"
        path.write_text('[paths]\ndata_dir="runtime"\ncraftable_snapshots="captured"\n' + extra, encoding="utf-8")
        return path

    def test_configuration_is_lazy_and_resolves_craftable_paths(self):
        path = self.config_file('[craftable]\nheadless=true\n[craftable.stores]\nTriphammer="14375"\n')
        config = load_config(path, environ={})
        services = create_services(config)
        self.assertEqual(services["craftable_sync"].store_names(), ["Triphammer"])
        self.assertEqual(config.craftable_snapshot_dir, self.root / "captured")
        self.assertFalse((self.root / "runtime").exists())

    def test_invalid_settings_are_reported_as_configuration_errors(self):
        for extra in ['[craftable]\nheadless="true"', '[craftable]\ntimeout_seconds=nan',
                      '[craftable]\nbase_url=42', '[craftable]\nbase_url="http://example.com"',
                      '[craftable]\nbase_url="https://["', '[craftable]\nbase_url="https://example.com:wrong"',
                      '[craftable]\nusername_env="not a name"', '[craftable]\nunknown=true',
                      '[craftable]\nstores=[]', '[craftable.stores]\nTriphammer=14375',
                      '[craftable.stores]\nTriphammer="14375"\ntriphammer="14375"']:
            with self.subTest(extra=extra), self.assertRaises(ConfigurationError):
                load_config(self.config_file(extra), environ={})

    def test_real_cli_replays_validates_and_reports_failure_with_exit_code_one(self):
        path = self.config_file()
        file = self.file([source_order()])
        for flags, expected, label in [(["--dry-run", "--create-items"], 0, "would_create"),
                                       ([], 1, "failed"), (["--create-items"], 0, "created"),
                                       ([], 0, "unchanged")]:
            out, err = io.StringIO(), io.StringIO()
            with patch.dict("os.environ", {}, clear=True), redirect_stdout(out), redirect_stderr(err):
                code = main(["--config", str(path), "sync", "craftable", "orders", "--from-file", str(file), *flags])
            self.assertEqual(code, expected, err.getvalue())
            self.assertIn(label, out.getvalue() + err.getvalue())
        self.assertFalse((self.root / "captured").exists())

    def test_about_and_help_do_not_require_a_craftable_account_or_browser(self):
        path = self.config_file()
        for command in [["about"], ["help", "sync"], ["sync", "--help"]]:
            with patch.dict("os.environ", {}, clear=True), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--config", str(path), *command]), 0)


class OriginalDatabaseMigrationTests(TestCase):
    def test_original_schema_and_records_upgrade_in_place(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "original.sqlite3"
            with sqlite3.connect(file) as connection:
                for statement in MIGRATIONS[0]:
                    connection.execute(statement)
                connection.execute("PRAGMA user_version = 1")
                connection.execute("INSERT INTO stores VALUES ('S', 'Triphammer', '', '', '', '', 1)")
                connection.execute("INSERT INTO vendors VALUES ('V', 'Supplier', '', '', '0', 0, '', '', '', 1)")
                connection.execute("INSERT INTO items VALUES ('I', 'Flour', NULL, NULL, 'lb', 1, 1, NULL)")
                connection.execute("INSERT INTO orders VALUES (1, 'S', 'V', '2026-12-01')")
                connection.execute("INSERT INTO order_items VALUES (1, 0, 'I', '001', '1.5', '2.00', '0')")
            database = Database(file)
            with database.session() as session:
                order = session.orders.get(1)
                self.assertEqual(order.items[0].item_id, "I")
                self.assertEqual(order.total_cost, Decimal(0))
                self.assertIsNone(order.items[0].pack_size)
                order.items[0].pack_size = "1/50 LB"
                session.orders.save(order)
                session.order_imports.bind("craftable", order)
            with database.session() as session:
                self.assertEqual(session.orders.get(1).items[0].pack_size, "1/50 LB")
                self.assertEqual(session.order_imports.get_order("craftable", "Triphammer", "Supplier").id, 1)
