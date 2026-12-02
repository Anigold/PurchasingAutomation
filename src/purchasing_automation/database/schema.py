"""Ordered, transactional schema migrations. Append migrations; never edit applied ones."""

from __future__ import annotations

import sqlite3

from .errors import DatabaseError


MIGRATIONS: tuple[tuple[str, ...], ...] = ((
    """CREATE TABLE stores (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(trim(id)) > 0),
        name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK(length(trim(name)) > 0),
        code TEXT NOT NULL, special_notes TEXT NOT NULL, address TEXT NOT NULL,
        phone_number TEXT NOT NULL, is_active INTEGER NOT NULL CHECK(is_active IN (0, 1))
    )""",
    """CREATE TABLE store_contacts (
        store_id TEXT NOT NULL REFERENCES stores(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, name TEXT NOT NULL, title TEXT NOT NULL,
        email TEXT NOT NULL, phone TEXT NOT NULL, PRIMARY KEY(store_id, position)
    )""",
    """CREATE TABLE vendors (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(trim(id)) > 0),
        name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK(length(trim(name)) > 0),
        order_format TEXT NOT NULL, special_notes TEXT NOT NULL,
        min_order_value TEXT NOT NULL, min_order_cases INTEGER NOT NULL CHECK(min_order_cases >= 0),
        ordering_email TEXT NOT NULL, ordering_portal_url TEXT NOT NULL,
        ordering_phone TEXT NOT NULL, is_active INTEGER NOT NULL CHECK(is_active IN (0, 1))
    )""",
    """CREATE TABLE vendor_contacts (
        vendor_id TEXT NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, name TEXT NOT NULL, title TEXT NOT NULL, email TEXT NOT NULL,
        phone TEXT NOT NULL, PRIMARY KEY(vendor_id, position)
    )""",
    """CREATE TABLE vendor_ordering_methods (
        vendor_id TEXT NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, method TEXT NOT NULL, PRIMARY KEY(vendor_id, position)
    )""",
    """CREATE TABLE vendor_schedules (
        vendor_id TEXT NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, order_day TEXT NOT NULL, cutoff_time TEXT NOT NULL,
        PRIMARY KEY(vendor_id, position)
    )""",
    """CREATE TABLE vendor_delivery_days (
        vendor_id TEXT NOT NULL, schedule_position INTEGER NOT NULL,
        position INTEGER NOT NULL, day TEXT NOT NULL,
        PRIMARY KEY(vendor_id, schedule_position, position),
        FOREIGN KEY(vendor_id, schedule_position)
            REFERENCES vendor_schedules(vendor_id, position) ON DELETE CASCADE
    )""",
    """CREATE TABLE vendor_store_accounts (
        vendor_id TEXT NOT NULL REFERENCES vendors(id) ON DELETE CASCADE,
        store_id TEXT NOT NULL REFERENCES stores(id), account_id TEXT NOT NULL,
        PRIMARY KEY(vendor_id, store_id)
    )""",
    """CREATE TABLE items (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(trim(id)) > 0),
        name TEXT NOT NULL CHECK(length(trim(name)) > 0),
        category TEXT, subcategory TEXT, count_unit TEXT CHECK(count_unit IS NULL OR length(trim(count_unit)) > 0),
        is_active INTEGER NOT NULL CHECK(is_active IN (0, 1)),
        is_inventoried INTEGER NOT NULL CHECK(is_inventoried IN (0, 1)), notes TEXT
    )""",
    """CREATE TABLE item_aliases (
        item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, alias TEXT NOT NULL, PRIMARY KEY(item_id, position)
    )""",
    """CREATE TABLE store_item_info (
        item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
        store_id TEXT NOT NULL REFERENCES stores(id), position INTEGER NOT NULL,
        store_name TEXT NOT NULL, par TEXT, on_hand TEXT, last_counted TEXT,
        is_active INTEGER NOT NULL CHECK(is_active IN (0, 1)),
        PRIMARY KEY(item_id, store_id), UNIQUE(item_id, position)
    )""",
    """CREATE TABLE vendor_item_info (
        item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, vendor_id TEXT NOT NULL REFERENCES vendors(id),
        sku TEXT NOT NULL, order_unit TEXT NOT NULL, vendor_name TEXT,
        unit_size TEXT, last_price TEXT, last_ordered TEXT,
        is_primary INTEGER NOT NULL CHECK(is_primary IN (0, 1)),
        is_orderable INTEGER NOT NULL CHECK(is_orderable IN (0, 1)),
        is_active INTEGER NOT NULL CHECK(is_active IN (0, 1)),
        PRIMARY KEY(item_id, position), UNIQUE(item_id, vendor_id, sku, order_unit)
    )""",
    """CREATE TABLE orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        store_id TEXT NOT NULL REFERENCES stores(id),
        vendor_id TEXT NOT NULL REFERENCES vendors(id), order_date TEXT NOT NULL
    )""",
    """CREATE TABLE order_items (
        order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, item_id TEXT NOT NULL REFERENCES items(id),
        sku TEXT NOT NULL, quantity TEXT NOT NULL, cost_per TEXT NOT NULL,
        total_override TEXT, PRIMARY KEY(order_id, position)
    )""",
    """CREATE TABLE transfers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        origin_id TEXT NOT NULL REFERENCES stores(id),
        destination_id TEXT NOT NULL REFERENCES stores(id), transfer_date TEXT NOT NULL
    )""",
    """CREATE TABLE transfer_items (
        transfer_id INTEGER NOT NULL REFERENCES transfers(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, item_id TEXT NOT NULL REFERENCES items(id),
        quantity TEXT NOT NULL, PRIMARY KEY(transfer_id, position)
    )""",
    """CREATE TABLE audits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        store_id TEXT NOT NULL REFERENCES stores(id), audit_date TEXT NOT NULL,
        audit_type TEXT NOT NULL CHECK(audit_type IN ('FULL', 'PARTIAL')), auditor TEXT NOT NULL
    )""",
    """CREATE TABLE audit_items (
        audit_id INTEGER NOT NULL REFERENCES audits(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, item_id TEXT NOT NULL REFERENCES items(id),
        on_hand TEXT, PRIMARY KEY(audit_id, position)
    )""",
    """CREATE TABLE tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL CHECK(kind IN ('vendor_order', 'custom')),
        title TEXT NOT NULL CHECK(length(trim(title)) > 0),
        done INTEGER NOT NULL CHECK(done IN (0, 1)),
        vendor_id TEXT REFERENCES vendors(id), store_id TEXT REFERENCES stores(id),
        notes TEXT, due_time TEXT, due_at TEXT
    )""",
    "CREATE INDEX items_name ON items(name COLLATE NOCASE)",
    "CREATE INDEX store_item_store ON store_item_info(store_id)",
    "CREATE INDEX vendor_item_vendor ON vendor_item_info(vendor_id)",
    "CREATE INDEX vendor_account_store ON vendor_store_accounts(store_id)",
    "CREATE INDEX orders_store_date ON orders(store_id, order_date)",
    "CREATE INDEX orders_vendor ON orders(vendor_id)",
    "CREATE INDEX order_items_item ON order_items(item_id)",
    "CREATE INDEX transfers_origin_date ON transfers(origin_id, transfer_date)",
    "CREATE INDEX transfers_destination ON transfers(destination_id)",
    "CREATE INDEX transfer_items_item ON transfer_items(item_id)",
    "CREATE INDEX audits_store_date ON audits(store_id, audit_date)",
    "CREATE INDEX audit_items_item ON audit_items(item_id)",
    "CREATE INDEX tasks_store_done ON tasks(store_id, done)",
    "CREATE INDEX tasks_vendor ON tasks(vendor_id)",
), (
    "ALTER TABLE order_items ADD COLUMN pack_size TEXT",
    """CREATE TABLE order_imports (
        source TEXT NOT NULL CHECK(length(trim(source)) > 0),
        store_id TEXT NOT NULL REFERENCES stores(id),
        vendor_id TEXT NOT NULL REFERENCES vendors(id),
        order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE,
        PRIMARY KEY(source, store_id, vendor_id)
    )""",
))


def migrate(connection: sqlite3.Connection) -> int:
    """Take the writer lock before inspecting the version; migrate all or nothing."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise DatabaseError(f"Database schema {version} is newer than supported schema {len(MIGRATIONS)}.")
        for number, statements in enumerate(MIGRATIONS[version:], start=version + 1):
            for statement in statements:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {number}")
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    return len(MIGRATIONS)

