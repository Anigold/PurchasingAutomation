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
            OrderItem(Item("FLOUR", "Flour"), "1", "0.1", "0.2"),
            OrderItem(Item("SALT", "Salt"), "2", 0.2, 0.3),
        ])
        self.assertEqual(order.total_cost, Decimal("0.08"))
        self.assertEqual(order.total_quantity, Decimal("0.3"))

    def test_explicit_zero_and_vendor_extended_prices_are_preserved(self):
        free = OrderItem(Item("SAMPLE", "Sample"), "1", 2, 10, total_cost=0)
        invoiced = OrderItem(Item("FLOUR", "Flour"), "2", 3, "3.333", total_cost="10.00")
        order = Order("Bakery", "Supplier", "2026-12-02", [free, invoiced])
        self.assertEqual(free.total_cost, Decimal("0"))
        self.assertEqual(order.total_cost, Decimal("10.00"))

    def test_totals_follow_line_edits_and_added_removed_items(self):
        flour = OrderItem(Item("FLOUR", "Flour"), "1", 2, "1.50")
        order = Order("Bakery", "Supplier", "2026-12-02", [flour])
        self.assertEqual(order.total_cost, Decimal("3.00"))
        flour.quantity = "2.5"
        self.assertEqual(order.total_cost, Decimal("3.750"))
        flour.cost_per = "2"
        self.assertEqual(order.total_cost, Decimal("5.0"))
        order.items.append(OrderItem(Item("SALT", "Salt"), "2", 1, "0.10"))
        self.assertEqual(order.total_cost, Decimal("5.10"))
        order.items.pop(0)
        self.assertEqual(order.total_cost, Decimal("0.10"))

    def test_price_override_can_be_released_explicitly(self):
        item = OrderItem(Item("SAMPLE", "Sample"), "1", 1, 5, total_cost=0)
        item.quantity = 4
        self.assertEqual(item.total_cost, 0)
        item.total_cost = None
        self.assertEqual(item.total_cost, 20)

    def test_signed_values_can_represent_returns_and_credits(self):
        order = Order("Bakery", "Supplier", "2026-12-02", [
            OrderItem(Item("FLOUR", "Returned flour"), "1", -2, 5),
        ])
        self.assertEqual(order.total_cost, Decimal("-10"))

    def test_invalid_numeric_values_are_rejected_on_creation_and_update(self):
        for value in ["NaN", "Infinity", float("inf"), "not a number", True]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    OrderItem(Item("FLOUR", "Flour"), "1", value, 2)
                with self.assertRaises(ValueError):
                    OrderItem(Item("FLOUR", "Flour"), "1", 2, value)
                with self.assertRaises(ValueError):
                    OrderItem(Item("FLOUR", "Flour"), "1", 2, 2, total_cost=value)
                item = OrderItem(Item("FLOUR", "Flour"), "1", 1, 2)
                with self.assertRaises(ValueError):
                    item.quantity = value
                with self.assertRaises(ValueError):
                    item.cost_per = value
                with self.assertRaises(ValueError):
                    item.total_cost = value
                self.assertEqual((item.quantity, item.cost_per, item.total_cost), (1, 2, 2))

    def test_empty_orders_have_zero_totals_and_independent_item_lists(self):
        first = Order("Bakery", "Supplier", "2026-12-02")
        second = Order("Triphammer", "Supplier", "2026-12-02")
        self.assertEqual(first.total_cost, Decimal("0"))
        first.items.append(OrderItem(Item("FLOUR", "Flour"), "1", 1, 2))
        self.assertEqual(second.items, [])

    def test_combiner_groups_duplicate_items_by_store_with_stable_columns(self):
        orders = [
            Order("Triphammer", "Supplier", "2026-12-02", [
                OrderItem(Item("FLOUR", "Flour"), "1", "0.2", 2),
            ]),
            Order("Bakery", "Supplier", "2026-12-02", [
                OrderItem(Item("FLOUR", "Flour"), "1", "0.1", 2),
                OrderItem(Item("FLOUR", "Flour"), "1", "0.2", 2),
                OrderItem(Item("SALT", "Salt"), "2", 1, 1),
            ]),
        ]
        result = OrderCombiner.combine(iter(orders))
        self.assertEqual(result.headers, ["Item Name", "Bakery", "Triphammer"])
        self.assertEqual(result.rows, [
            ["Flour", Decimal("0.3"), Decimal("0.2")],
            ["Salt", Decimal("1"), Decimal("0")],
        ])
        self.assertEqual(len(orders[1].items), 3)

    def test_combiner_distinguishes_catalog_ids_and_combines_vendor_skus(self):
        flour = Item("FLOUR-A", "Flour")
        other_flour = Item("FLOUR-B", "Flour")
        orders = [Order("Bakery", "Supplier", "2026-12-02", [
            OrderItem(other_flour, "SKU-B", 3, 1),
            OrderItem(flour, "SKU-A", 1, 1),
            OrderItem(Item("FLOUR-A", "Flour"), "SKU-C", 4, 1),
        ])]
        self.assertEqual(OrderCombiner.combine(orders).rows, [
            ["Flour", Decimal("5")], ["Flour", Decimal("3")],
        ])

    def test_combiner_rejects_conflicting_names_for_one_catalog_id(self):
        order = Order("Bakery", "Supplier", "2026-12-02", [
            OrderItem(Item("FLOUR", "Flour"), "1", 1, 2),
            OrderItem(Item("FLOUR", "Salt"), "2", 1, 2),
        ])
        with self.assertRaisesRegex(ValueError, "same ID"):
            OrderCombiner.combine([order])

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


class ItemWrapperTests(TestCase):
    @staticmethod
    def wrappers(item):
        return [OrderItem(item, "VENDOR-SKU", 1, 2), TransferItem(item, 1), AuditItem(item, 1)]

    def test_all_domain_lines_share_catalog_data_and_follow_catalog_edits(self):
        item = Item("FLOUR", "Flour", count_unit="lb", category="Dry goods",
                    aliases=["Bread flour"], store_info=[StoreItemInfo("Bakery", "BAKERY")],
                    vendor_info=[VendorItemInfo("V", "FLOUR", "SKU", "bag")])
        lines = self.wrappers(item)
        for line in lines:
            self.assertIs(line.item, item)
            self.assertEqual((line.item_id, line.name), ("FLOUR", "Flour"))
            self.assertEqual(line.item.category, "Dry goods")
            self.assertIs(line.item.store_info, item.store_info)
            self.assertIs(line.item.vendor_info, item.vendor_info)
            self.assertIs(line.item.aliases, item.aliases)

        item.id, item.name, item.count_unit = " BREAD-FLOUR ", " Bread flour ", " kg "
        for line in lines:
            self.assertEqual((line.item_id, line.name), ("BREAD-FLOUR", "Bread flour"))
        self.assertEqual((lines[2].item_name, lines[2].count_unit), ("Bread flour", "kg"))
        with self.assertRaises(AttributeError):
            lines[2].count_unit = "lb"
        with self.assertRaises(AttributeError):
            lines[2].item_name = "Salt"
        for line in lines:
            with self.assertRaises(AttributeError):
                line.name = "Salt"
            with self.assertRaises(AttributeError):
                line.item_id = "SALT"

    def test_wrappers_require_items_on_creation_and_reference_replacement(self):
        factories = [lambda item: OrderItem(item, "SKU", 1, 2),
                     lambda item: TransferItem(item, 1), lambda item: AuditItem(item)]
        for invalid in [None, "Flour", {"id": "FLOUR", "name": "Flour"}, 1]:
            for factory in factories:
                with self.subTest(invalid=invalid, factory=factory):
                    with self.assertRaisesRegex(TypeError, "Item instance"):
                        factory(invalid)
                    original = Item("FLOUR", "Flour")
                    line = factory(original)
                    with self.assertRaisesRegex(TypeError, "Item instance"):
                        line.item = invalid
                    self.assertIs(line.item, original)

        replacement = Item("SALT", "Salt", count_unit="lb")
        lines = self.wrappers(Item("FLOUR", "Flour"))
        for line in lines:
            line.item = replacement
            self.assertEqual((line.item_id, line.name), ("SALT", "Salt"))
        self.assertEqual((lines[2].item_name, lines[2].count_unit), ("Salt", "lb"))

    def test_catalog_identity_and_count_unit_remain_valid_after_edits(self):
        item = Item("FLOUR", "Flour", count_unit="lb")
        for field in ["id", "name", "count_unit"]:
            for invalid in ["", " ", 1, True, None]:
                if field == "count_unit" and invalid is None:
                    continue
                with self.subTest(field=field, invalid=invalid):
                    with self.assertRaises(ValueError):
                        Item(**{"id": "FLOUR", "name": "Flour", field: invalid})
                    previous = getattr(item, field)
                    with self.assertRaises(ValueError):
                        setattr(item, field, invalid)
                    self.assertEqual(getattr(item, field), previous)
        item.count_unit = None
        self.assertIsNone(AuditItem(item).count_unit)

    def test_transfer_and_audit_numeric_validation_also_applies_to_edits(self):
        item = Item("FLOUR", "Flour")
        for invalid in ["NaN", "Infinity", float("inf"), "not a number", True]:
            for wrapper, field in [(TransferItem, "quantity"), (AuditItem, "on_hand")]:
                with self.subTest(invalid=invalid, wrapper=wrapper):
                    with self.assertRaises(ValueError):
                        wrapper(item, invalid)
                    line = wrapper(item, 1)
                    with self.assertRaises(ValueError):
                        setattr(line, field, invalid)
                    self.assertEqual(getattr(line, field), Decimal("1"))
        transfer, audit = TransferItem(item, "1.5"), AuditItem(item, "0")
        transfer.quantity, audit.on_hand = "-2.25", "2.25"
        self.assertEqual((transfer.quantity, audit.on_hand), (Decimal("-2.25"), Decimal("2.25")))
        for uncounted in [None, "", " "]:
            audit.on_hand = uncounted
            self.assertIsNone(audit.on_hand)


class OperationalDomainTests(TestCase):
    def test_order_to_transfer_uses_explicit_origin_and_independent_lines(self):
        item = Item("FLOUR", "Flour", count_unit="lb", category="Dry goods")
        line = OrderItem(item, "1", "1.5", 10)
        order = Order("Triphammer", "Commissary vendor", "2026-12-02", [line])
        transfer = order_to_transfer(order, origin="Bakery")
        self.assertEqual((transfer.origin, transfer.destination, transfer.transfer_date),
                         ("Bakery", "Triphammer", "2026-12-02"))
        self.assertEqual(transfer.transfer_items[0].quantity, Decimal("1.5"))
        self.assertIsNot(transfer.transfer_items[0], line)
        self.assertIs(transfer.transfer_items[0].item, item)
        item.name = "Bread flour"
        self.assertEqual((line.name, transfer.transfer_items[0].name), ("Bread flour", "Bread flour"))
        transfer.transfer_items[0].quantity = Decimal("3")
        self.assertEqual(line.quantity, Decimal("1.5"))
        self.assertEqual(len(order.items), 1)

    def test_transfer_conversion_accepts_explicit_destination_and_date(self):
        order = Order("Triphammer", "Commissary vendor", "2026-12-02")
        transfer = order_to_transfer(order, origin="Bakery", destination="Easthill", transfer_date="2026-12-03")
        self.assertEqual((transfer.destination, transfer.transfer_date), ("Easthill", "2026-12-03"))

    def test_transfer_models_validate_quantity_and_store_names(self):
        with self.assertRaises(ValueError):
            TransferItem(Item("FLOUR", "Flour"), "NaN")
        with self.assertRaises(ValueError):
            Transfer([], "", "Triphammer", "2026-12-02")

    def test_audit_preserves_uncounted_and_explicit_zero_counts(self):
        audit = Audit("Bakery", "2026-12-02", " full ", "Manager", [
            AuditItem(Item("FLOUR", "Flour", count_unit="lb"), "0"),
            AuditItem(Item("SALT", "Salt", count_unit="lb"), ""),
            AuditItem(Item("MILK", "Milk", count_unit="gallon"), "2.25"),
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
        first.items.append(AuditItem(Item("FLOUR", "Flour", count_unit="lb"), 2))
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
            from purchasing_automation.domain import AuditItem, Item, Order, OrderItem, order_to_transfer
            item = Item("FLOUR", "Flour", count_unit="lb")
            order = Order("Triphammer", "Supplier", "2026-12-02", [OrderItem(item, "1", 2, 5)])
            assert order.total_cost == 10
            transfer = order_to_transfer(order, origin="Bakery")
            assert transfer.destination == "Triphammer"
            assert transfer.transfer_items[0].item is item
            assert AuditItem(item, "0").count_unit == "lb"
        ''')
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
