"""Business behavior and isolation of the imported operational domains."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from decimal import Decimal
from unittest import TestCase

from purchasing_automation.domain import (
    Audit, AuditItem, ContactInfo, Item, Order, OrderCombiner, OrderItem,
    OrderingInfo, ScheduleEntry, Store, StoreContact, StoreItemInfo,
    ToDo, Transfer, TransferItem, Vendor, VendorItemInfo, order_to_transfer,
)


class OrderTests(TestCase):
    def test_decimal_amounts_and_fractional_quantities_are_exact(self):
        order = Order("Bakery", "Supplier", "2026-12-02", [
            OrderItem("1", "Flour", "0.1", "0.2"),
            OrderItem("2", "Salt", 0.2, 0.3),
        ])
        self.assertEqual(order.total_cost, Decimal("0.08"))
        self.assertEqual(order.total_quantity, Decimal("0.3"))

    def test_explicit_zero_and_vendor_extended_prices_are_preserved(self):
        free = OrderItem("1", "Sample", 2, 10, total_cost=0)
        invoiced = OrderItem("2", "Flour", 3, "3.333", total_cost="10.00")
        order = Order("Bakery", "Supplier", "2026-12-02", [free, invoiced])
        self.assertEqual(free.total_cost, Decimal("0"))
        self.assertEqual(order.total_cost, Decimal("10.00"))

    def test_totals_follow_line_edits_and_added_removed_items(self):
        flour = OrderItem("1", "Flour", 2, "1.50")
        order = Order("Bakery", "Supplier", "2026-12-02", [flour])
        self.assertEqual(order.total_cost, Decimal("3.00"))
        flour.quantity = "2.5"
        self.assertEqual(order.total_cost, Decimal("3.750"))
        flour.cost_per = "2"
        self.assertEqual(order.total_cost, Decimal("5.0"))
        order.items.append(OrderItem("2", "Salt", 1, "0.10"))
        self.assertEqual(order.total_cost, Decimal("5.10"))
        order.items.pop(0)
        self.assertEqual(order.total_cost, Decimal("0.10"))

    def test_price_override_can_be_released_explicitly(self):
        item = OrderItem("1", "Sample", 1, 5, total_cost=0)
        item.quantity = 4
        self.assertEqual(item.total_cost, 0)
        item.total_cost = None
        self.assertEqual(item.total_cost, 20)

    def test_signed_values_can_represent_returns_and_credits(self):
        order = Order("Bakery", "Supplier", "2026-12-02", [OrderItem("1", "Returned flour", -2, 5)])
        self.assertEqual(order.total_cost, Decimal("-10"))

    def test_invalid_numeric_values_are_rejected_on_creation_and_update(self):
        for value in ["NaN", "Infinity", float("inf"), "not a number", True]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    OrderItem("1", "Flour", value, 2)
                with self.assertRaises(ValueError):
                    OrderItem("1", "Flour", 2, value)
                with self.assertRaises(ValueError):
                    OrderItem("1", "Flour", 2, 2, total_cost=value)
                item = OrderItem("1", "Flour", 1, 2)
                with self.assertRaises(ValueError):
                    item.quantity = value

    def test_empty_orders_have_zero_totals_and_independent_item_lists(self):
        first = Order("Bakery", "Supplier", "2026-12-02")
        second = Order("Triphammer", "Supplier", "2026-12-02")
        self.assertEqual(first.total_cost, Decimal("0"))
        first.items.append(OrderItem("1", "Flour", 1, 2))
        self.assertEqual(second.items, [])

    def test_combiner_groups_duplicate_items_by_store_with_stable_columns(self):
        orders = [
            Order("Triphammer", "Supplier", "2026-12-02", [OrderItem("1", "Flour", "0.2", 2)]),
            Order("Bakery", "Supplier", "2026-12-02", [
                OrderItem("1", "Flour", "0.1", 2), OrderItem("1", "Flour", "0.2", 2),
                OrderItem("2", "Salt", 1, 1),
            ]),
        ]
        result = OrderCombiner.combine(iter(orders))
        self.assertEqual(result.headers, ["Item Name", "Bakery", "Triphammer"])
        self.assertEqual(result.rows, [
            ["Flour", Decimal("0.3"), Decimal("0.2")],
            ["Salt", Decimal("1"), Decimal("0")],
        ])
        self.assertEqual(len(orders[1].items), 3)

    def test_combiner_rejects_empty_input_and_incompatible_vendors(self):
        with self.assertRaises(ValueError):
            OrderCombiner.combine([])
        with self.assertRaisesRegex(ValueError, "one vendor"):
            OrderCombiner.combine([Order("Bakery", "A", ""), Order("Bakery", "B", "")])


class CatalogTests(TestCase):
    def test_catalog_item_retains_vendor_sources_store_data_and_aliases(self):
        source = VendorItemInfo("SYSCO", "FLOUR", "SKU-1", "bag", vendor_name="Sysco",
                                unit_size="50", last_price="28.90", is_primary=True)
        stock = StoreItemInfo("Bakery", "BAKERY", par="2.5", on_hand="0", last_counted="2026-12-02")
        item = Item("FLOUR", "Flour", category="Dry goods", count_unit="lb",
                    vendor_info=[source], store_info=[stock], aliases=["Bread flour"])
        self.assertEqual(item.vendor_info[0].last_price, Decimal("28.90"))
        self.assertEqual(item.vendor_info[0].unit_size, Decimal("50"))
        self.assertEqual(item.store_info[0].par, Decimal("2.5"))
        self.assertEqual(item.store_info[0].on_hand, Decimal("0"))
        self.assertEqual(item.aliases, ["Bread flour"])

    def test_unknown_store_quantities_and_prices_remain_distinct_from_zero(self):
        stock = StoreItemInfo("Bakery", "BAKERY", par="", on_hand=None)
        source = VendorItemInfo("VENDOR", "ITEM", "SKU", "case", last_price="")
        self.assertIsNone(stock.par)
        self.assertIsNone(stock.on_hand)
        self.assertIsNone(source.last_price)

    def test_item_collections_are_not_shared_between_instances(self):
        first, second = Item("1", "Flour"), Item("2", "Salt")
        first.aliases.append("Bread flour")
        first.store_info.append(StoreItemInfo("Bakery", "BAKERY"))
        first.vendor_info.append(VendorItemInfo("V", "1", "SKU", "case"))
        self.assertEqual((second.aliases, second.store_info, second.vendor_info), ([], [], []))

    def test_store_and_vendor_contact_and_schedule_information_are_preserved(self):
        store = Store(" Bakery ", code="BKY", id="BAKERY", contacts=[StoreContact("Manager", email="a@example.com")])
        ordering = OrderingInfo(method=["email"], email="orders@example.com", schedule=[
            ScheduleEntry("Monday", delivery_days=["Tuesday"], cutoff_time="14:00")
        ])
        vendor = Vendor("Supplier", "SUPPLIER", ordering=ordering,
                        internal_contacts=[ContactInfo("Buyer", phone="555-0100")],
                        store_ids={"BAKERY": "ACCOUNT-1"})
        self.assertEqual(store.name, "Bakery")
        self.assertEqual(store.contacts[0].email, "a@example.com")
        self.assertEqual(vendor.ordering.schedule[0].delivery_days, ["Tuesday"])
        self.assertEqual(vendor.store_ids["BAKERY"], "ACCOUNT-1")

    def test_vendor_minimums_use_both_price_and_case_count(self):
        vendor = Vendor("Supplier", "SUPPLIER", min_order_value="100.10", min_order_cases=5)
        self.assertFalse(vendor.minimums_met(value="100.09", cases=5))
        self.assertFalse(vendor.minimums_met(value="100.10", cases=4))
        self.assertTrue(vendor.minimums_met(value="100.10", cases=5))

    def test_invalid_minimums_and_empty_identities_are_rejected(self):
        for values in [{"min_order_value": -1}, {"min_order_cases": -1}, {"min_order_cases": True}]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                Vendor("Supplier", "SUPPLIER", **values)
        for create in [lambda: Item("", "Flour"), lambda: Store(" "), lambda: Vendor("", "ID")]:
            with self.assertRaises(ValueError):
                create()

    def test_vendor_and_store_nested_defaults_are_not_shared(self):
        first, second = Vendor("A", "A"), Vendor("B", "B")
        first.ordering.method.append("email")
        first.store_ids["BAKERY"] = "ACCOUNT-1"
        first.internal_contacts.append(ContactInfo("Buyer"))
        self.assertEqual(second.ordering.method, [])
        self.assertEqual(second.store_ids, {})
        self.assertEqual(second.internal_contacts, [])
        first_store, second_store = Store("Bakery"), Store("Triphammer")
        first_store.contacts.append(StoreContact("Manager"))
        self.assertEqual(second_store.contacts, [])


class OperationalDomainTests(TestCase):
    def test_order_to_transfer_uses_explicit_origin_and_independent_lines(self):
        line = OrderItem("1", "Flour", "1.5", 10)
        order = Order("Triphammer", "Commissary vendor", "2026-12-02", [line])
        transfer = order_to_transfer(order, origin="Bakery")
        self.assertEqual((transfer.origin, transfer.destination, transfer.transfer_date),
                         ("Bakery", "Triphammer", "2026-12-02"))
        self.assertEqual(transfer.transfer_items[0].quantity, Decimal("1.5"))
        transfer.transfer_items[0].quantity = Decimal("3")
        self.assertEqual(line.quantity, Decimal("1.5"))
        self.assertEqual(len(order.items), 1)

    def test_transfer_conversion_accepts_explicit_destination_and_date(self):
        order = Order("Triphammer", "Commissary vendor", "2026-12-02")
        transfer = order_to_transfer(order, origin="Bakery", destination="Easthill", transfer_date="2026-12-03")
        self.assertEqual((transfer.destination, transfer.transfer_date), ("Easthill", "2026-12-03"))

    def test_transfer_models_validate_quantity_and_store_names(self):
        with self.assertRaises(ValueError):
            TransferItem("Flour", "NaN")
        with self.assertRaises(ValueError):
            Transfer([], "", "Triphammer", "2026-12-02")

    def test_audit_preserves_uncounted_and_explicit_zero_counts(self):
        audit = Audit("Bakery", "2026-12-02", " full ", "Manager", [
            AuditItem("Flour", "lb", "0"), AuditItem("Salt", "lb", ""),
            AuditItem("Milk", "gallon", "2.25"),
        ])
        self.assertEqual(audit.audit_type, "FULL")
        self.assertEqual(audit.items[0].on_hand, Decimal("0"))
        self.assertIsNone(audit.items[1].on_hand)
        self.assertEqual(audit.items[2].on_hand, Decimal("2.25"))
        with self.assertRaises(ValueError):
            Audit("Bakery", "2026-12-02", "UNKNOWN", "Manager")

    def test_audits_have_independent_line_collections(self):
        first = Audit("Bakery", "2026-12-02", "PARTIAL", "Manager")
        second = Audit("Triphammer", "2026-12-02", "PARTIAL", "Manager")
        first.items.append(AuditItem("Flour", "lb", 2))
        self.assertEqual(second.items, [])

    def test_task_keys_merge_vendor_followups_and_distinguish_custom_tasks(self):
        first = ToDo("vendor_order", "Order paper", vendor=" Supplier ", store="Bakery")
        second = ToDo("vendor_order", "Place today's paper order", vendor="supplier", store="bakery")
        self.assertEqual(first.key(), second.key())
        self.assertNotEqual(ToDo("custom", "Count flour").key(), ToDo("custom", "Count milk").key())
        with self.assertRaises(ValueError):
            ToDo("unknown", "Task")


class DomainIsolationTests(TestCase):
    def test_domains_run_without_cli_logging_storage_or_browser_libraries(self):
        script = textwrap.dedent('''
            import importlib.abc
            import sys
            blocked = ("purchasing_automation.cli", "purchasing_automation.logging",
                       "purchasing_automation.logging_setup", "purchasing_automation.application",
                       "purchasing_automation.config", "prompt_toolkit", "selenium",
                       "openpyxl", "sqlalchemy")
            class DenyInfrastructure(importlib.abc.MetaPathFinder):
                def find_spec(self, fullname, path=None, target=None):
                    if any(fullname == prefix or fullname.startswith(prefix + ".") for prefix in blocked):
                        raise ImportError("Domain imported infrastructure: " + fullname)
            sys.meta_path.insert(0, DenyInfrastructure())
            from purchasing_automation.domain import Order, OrderItem, order_to_transfer
            order = Order("Triphammer", "Supplier", "2026-12-02", [OrderItem("1", "Flour", 2, 5)])
            assert order.total_cost == 10
            assert order_to_transfer(order, origin="Bakery").destination == "Triphammer"
        ''')
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
