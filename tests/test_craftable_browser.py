"""Validate the legacy table contract with DOM doubles; never contact Craftable."""

import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import MagicMock

from purchasing_automation.integrations.craftable.browser import CraftableBot
from purchasing_automation.integrations.craftable.config import CraftableConfig
from purchasing_automation.logging import LoggingConfig, LogManager


@skipUnless(importlib.util.find_spec("selenium"), "Install .[craftable] for browser adapter tests")
class CraftableBrowserTests(TestCase):
    def setUp(self):
        from selenium.webdriver.remote.webelement import WebElement

        self.driver = MagicMock()
        self.driver.current_url = ""
        self.page = "login"
        self.vendors = ["Supplier"]
        self.bad_lines = False

        def element(text="", children=None, click=None):
            node = MagicMock(spec=WebElement)
            node.text = text
            node.is_displayed.return_value = True
            node.is_enabled.return_value = True
            node.find_elements.side_effect = lambda by, selector: (children or {}).get((by, selector), [])
            node.find_element.side_effect = lambda by, selector: (children or {})[(by, selector)][0]
            if click:
                node.click.side_effect = click
            return node

        self.element = element
        self.email, self.password = element(), element()

        def signed_in():
            self.driver.current_url = "https://app.craftable.com/buyer/2/14375"

        self.submit = element(click=signed_in)
        self.form = element(children={("css selector", "fieldset input"): [self.email, self.password],
                                      ("tag name", "button"): [self.submit]})
        parent = element("ORDER DATE\n12/02/2026")
        self.date_label = element(children={("xpath", "./ancestor::div[1]"): [parent]})

        def get(url):
            self.driver.current_url = url
            self.page = "login" if url.endswith("/signin") else "list"

        def open_order():
            self.page = "details"

        def body():
            if self.page == "list":
                rows = [element(children={("tag name", "td"): [element(), element(),
                    element("12/02/2026", click=open_order), element(vendor), element(), element()]})
                        for vendor in self.vendors]
            else:
                name = element(children={("tag name", "a"): [element("Flour")]})
                cells = [element(), element(), element("000123"), name, element("1/50 LB"),
                         element("1.5"), element("$28.90"), element("$43.35")]
                rows = [element(children={("tag name", "td"): cells[:4] if self.bad_lines else cells})]
            return element(children={("xpath", "./tr"): rows})

        def find(by, selector):
            if selector == "//form":
                return self.form
            if selector == "tbody":
                return body()
            if 'label[text()="Order Date"]' in selector:
                return self.date_label
            raise AssertionError(f"Unexpected selector: {selector}")

        self.driver.get.side_effect = get
        self.driver.find_element.side_effect = find
        self.factory = MagicMock(return_value=self.driver)
        self.bot = CraftableBot(CraftableConfig(stores={"Triphammer": "14375"}, timeout_seconds=0.01),
                               driver_factory=self.factory,
                               environ={"CRAFTABLE_USERNAME": "test@example.com", "CRAFTABLE_PASSWORD": "test secret"})

    def test_single_page_order_is_read_using_store_vendor_and_browser_always_closes(self):
        result = list(self.bot.download_orders(["triphammer"]))[0]
        self.assertEqual(result.status, "ready")
        self.assertEqual((result.order.store, result.order.vendor), ("Triphammer", "Supplier"))
        self.assertEqual(result.order.items[0].sku, "000123")
        self.assertEqual(result.order.items[0].pack_size, "1/50 LB")
        self.driver.quit.assert_called_once()
        self.assertTrue(all("page=" not in call.args[0] for call in self.driver.get.call_args_list))

    def test_missing_credentials_and_unknown_store_fail_before_opening_browser(self):
        bot = CraftableBot(self.bot.config, driver_factory=self.factory, environ={})
        with self.assertRaisesRegex(ValueError, "CRAFTABLE_USERNAME"):
            list(bot.download_orders(["Triphammer"]))
        with self.assertRaisesRegex(ValueError, "navigation"):
            list(self.bot.download_orders(["Unknown"]))
        self.factory.assert_not_called()

    def test_login_failure_still_closes_driver(self):
        self.submit.click.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "sign-in did not complete"):
            list(self.bot.download_orders(["Triphammer"]))
        self.driver.quit.assert_called_once()

    def test_early_generator_close_releases_browser(self):
        generator = self.bot.download_orders(["Triphammer"])
        next(generator)
        self.driver.quit.assert_not_called()
        generator.close()
        self.driver.quit.assert_called_once()

    def test_missing_order_and_empty_store_are_distinct_from_failed_retrieval(self):
        row = list(self.bot.download_orders(["Triphammer"], ["Other Supplier"]))[0]
        self.assertEqual(row.status, "empty")
        self.vendors = []
        row = list(self.bot.download_orders(["Triphammer"]))[0]
        self.assertEqual(row.status, "empty")

    def test_malformed_line_fails_the_order_without_dropping_line_data(self):
        self.bad_lines = True
        with TemporaryDirectory() as folder:
            file = Path(folder) / "purchasing.log"
            with LogManager(LoggingConfig(file=file)):
                row = list(self.bot.download_orders(["Triphammer"]))[0]
            logged = file.read_text()
        self.assertIn("Could not read the Craftable order for Triphammer/Supplier", logged)
        self.assertIn("Traceback (most recent call last)", logged)
        self.assertEqual(row.status, "failed")
        self.assertIn("expected columns", row.message)

    def test_duplicate_pair_is_reported_as_unexpected_source_data(self):
        self.vendors = ["Supplier", "Supplier"]
        row = list(self.bot.download_orders(["Triphammer"]))[0]
        self.assertEqual(row.status, "failed")
        self.assertIn("one current order", row.message)

    def test_failed_store_does_not_prevent_an_independent_store_from_being_read(self):
        original_get = self.driver.get.side_effect

        def get(url):
            if "/11111/" in url:
                raise RuntimeError("Store unavailable")
            original_get(url)

        self.driver.get.side_effect = get
        bot = CraftableBot(CraftableConfig(stores={"Bakery": "11111", "Triphammer": "14375"}),
                           driver_factory=self.factory, environ=self.bot._environ)
        rows = list(bot.download_orders(["Bakery", "Triphammer"]))
        self.assertEqual([row.status for row in rows], ["failed", "ready"])
        self.driver.quit.assert_called_once()
