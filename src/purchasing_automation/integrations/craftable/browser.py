"""Retrieve current orders using the table layout from the original CraftableBot.

The order table is a single page with one order per Store + Vendor. Navigation
settings stay here; this adapter never creates domain IDs or writes purchasing data.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
import logging
import os
import re
from typing import Any
from urllib.parse import urlsplit

from .config import CraftableConfig, CraftableConfigurationError
from .records import DownloadResult, OrderData, name_key

logger = logging.getLogger(__name__)


def create_driver(config: CraftableConfig):
    try:
        from selenium import webdriver
    except ImportError as exc:
        raise RuntimeError('Live Craftable sync requires: python -m pip install -e ".[craftable]"') from exc
    options = webdriver.ChromeOptions()
    if config.headless:
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1440,1000")
    return webdriver.Chrome(options=options)


class CraftableBot:
    def __init__(self, config: CraftableConfig, *, driver_factory: Callable = create_driver,
                 environ: Mapping[str, str] | None = None) -> None:
        self.config = config
        self._driver_factory = driver_factory
        self._environ = environ

    def store_names(self) -> list[str]:
        return list(self.config.stores)

    @contextmanager
    def _session(self):
        environment = os.environ if self._environ is None else self._environ
        username, password = environment.get(self.config.username_env), environment.get(self.config.password_env)
        if not username or not password:
            raise CraftableConfigurationError(
                f"Set {self.config.username_env} and {self.config.password_env} before live synchronization.")
        driver = self._driver_factory(self.config)
        try:
            self._login(driver, username, password)
            yield driver
        finally:
            # Always close the entire driver, including after failed authentication.
            try:
                driver.quit()
            except Exception:
                logger.exception("Craftable browser cleanup failed")

    def _wait(self, driver, condition):
        from selenium.webdriver.support.ui import WebDriverWait
        return WebDriverWait(driver, self.config.timeout_seconds).until(condition)

    def _login(self, driver, username: str, password: str) -> None:
        from selenium.webdriver.support import expected_conditions as conditions
        from selenium.common.exceptions import TimeoutException

        driver.get(f"{self.config.base_url}/signin")
        form = self._wait(driver, conditions.visibility_of_element_located(("xpath", "//form")))
        inputs = form.find_elements("css selector", "fieldset input")
        if len(inputs) < 2:
            raise RuntimeError("Craftable sign-in form no longer matches the configured reader.")
        inputs[0].clear()
        inputs[0].send_keys(username)
        inputs[1].clear()
        inputs[1].send_keys(password)
        buttons = form.find_elements("tag name", "button")
        if not buttons:
            raise RuntimeError("Craftable sign-in button was not found.")
        buttons[0].click()
        try:
            self._wait(driver, lambda d: urlsplit(d.current_url).path.startswith(("/buyer/", "/director/")))
        except TimeoutException:
            raise RuntimeError("Craftable sign-in did not complete. Check credentials or any additional sign-in step.") from None
        logger.info("Craftable sign-in completed")

    def download_orders(self, stores: Sequence[str], vendors: Sequence[str] = ()) -> Iterator[DownloadResult]:
        routes = {name_key(name): (name, route) for name, route in self.config.stores.items()}
        selected = list(stores) or self.store_names()
        if not selected:
            raise CraftableConfigurationError("Configure [craftable.stores] before live synchronization.")
        unknown = [name for name in selected if name_key(name) not in routes]
        if unknown:
            raise CraftableConfigurationError(f"No Craftable navigation setting for: {', '.join(unknown)}.")

        with self._session() as driver:
            for selected_store in selected:
                store, route = routes[name_key(selected_store)]
                url = f"{self.config.base_url}/buyer/2/{route}/orders/list"
                logger.info("Reading current Craftable orders for %s", store)
                try:
                    driver.get(url)
                    available = self._vendors_on_page(driver)
                except Exception as exc:
                    logger.exception("Could not read the Craftable order list for %s", store)
                    yield DownloadResult(store, status="failed", message=f"Could not read order list: {exc}")
                    continue
                counts = Counter(name_key(name) for name in available)
                requested = list(vendors) if vendors else list(dict.fromkeys(available))
                if not requested:
                    yield DownloadResult(store, status="empty", message="No current orders.")
                for vendor in requested:
                    matches = [name for name in available if name_key(name) == name_key(vendor)]
                    if not matches:
                        yield DownloadResult(store, vendor, "empty", message="No matching current order.")
                        continue
                    vendor = matches[0]
                    try:
                        if counts[name_key(vendor)] != 1:
                            raise ValueError("Expected one current order for this Store + Vendor.")
                        order = self._read_order(driver, url, store, vendor)
                        yield DownloadResult(store, vendor, order=order)
                    except Exception as exc:
                        logger.exception("Could not read the Craftable order for %s/%s", store, vendor)
                        yield DownloadResult(store, vendor, "failed", message=f"Could not read order: {exc}")

    def _table_rows(self, driver) -> list[Any]:
        from selenium.webdriver.support import expected_conditions as conditions
        body = self._wait(driver, conditions.visibility_of_element_located(("tag name", "tbody")))
        return body.find_elements("xpath", "./tr")

    def _vendors_on_page(self, driver) -> list[str]:
        vendors = []
        for row in self._table_rows(driver):
            cells = row.find_elements("tag name", "td")
            if not cells:
                continue
            if len(cells) < 4 or not cells[3].text.strip():
                raise ValueError("Craftable order list contains an unrecognized row.")
            vendors.append(cells[3].text.strip())
        return vendors

    def _read_order(self, driver, list_url: str, store: str, vendor: str) -> OrderData:
        from selenium.webdriver.support import expected_conditions as conditions

        # Re-query after each navigation; never retain rows from the previous page.
        driver.get(list_url)
        for row in self._table_rows(driver):
            cells = row.find_elements("tag name", "td")
            if len(cells) >= 4 and name_key(cells[3].text) == name_key(vendor):
                self._wait(driver, conditions.element_to_be_clickable(cells[2])).click()
                break
        else:
            raise ValueError("The current order disappeared while refreshing the list.")
        label = self._wait(driver, conditions.visibility_of_element_located(
            ("xpath", '//div/label[text()="Order Date"]')))
        date_text = label.find_element("xpath", "./ancestor::div[1]").text
        date_text = re.sub(r"order\s+date\s*:?\s*", "", date_text, flags=re.IGNORECASE).strip()
        items = []
        for position, row in enumerate(self._table_rows(driver), start=1):
            cells = row.find_elements("tag name", "td")
            if not cells:
                continue
            if len(cells) < 8:
                raise ValueError(f"Order line {position} does not have the expected columns.")
            name = cells[3].find_element("tag name", "a").text
            items.append({"sku": cells[2].text, "name": name, "pack_size": cells[4].text,
                          "quantity": cells[5].text, "price": cells[6].text,
                          "extended_price": cells[7].text.strip() or None})
        return OrderData.from_mapping({"store": store, "vendor": vendor, "date": date_text, "items": items})
