"""Orders, transfers, audits, and work tasks. Lines reference saved catalog IDs."""

from __future__ import annotations

from ...domain import Audit, AuditItem, Order, OrderItem, ToDo, Transfer, TransferItem
from ...domain._values import required_text
from .base import Repository, decimal_text, flag, optional_decimal_text


class OrderRepository(Repository):
    table = "orders"
    integer_ids = True

    def save(self, order: Order) -> int:
        with self.session.write():
            key = self._save_header(order.id, {"store_id": self._reference("stores", order.store),
                                               "vendor_id": self._reference("vendors", order.vendor),
                                               "order_date": order.date})
            self.session.execute("DELETE FROM order_items WHERE order_id = ?", (key,))
            for position, line in enumerate(order.items):
                self.session.execute("INSERT INTO order_items "
                                     "(order_id, position, item_id, sku, quantity, cost_per, total_override, pack_size) "
                                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                     (key, position, line.item.id, line.sku,
                                      decimal_text(line.quantity, "Order quantity"), decimal_text(line.cost_per, "Unit cost"),
                                      optional_decimal_text(line.total_cost_override, "Line total"), line.pack_size))
        self.session.assign_id(order, key)
        return key

    def get(self, key: int) -> Order | None:
        row = self.session.execute(
            "SELECT o.*, s.name AS store_name, v.name AS vendor_name FROM orders o "
            "JOIN stores s ON s.id = o.store_id JOIN vendors v ON v.id = o.vendor_id WHERE o.id = ?",
            (self._key(key),),
        ).fetchone()
        if row is None:
            return None
        lines = [OrderItem(item=self._item(r["item_id"]), sku=r["sku"], quantity=r["quantity"],
                           cost_per=r["cost_per"], total_cost=r["total_override"], pack_size=r["pack_size"])
                 for r in self.session.execute("SELECT * FROM order_items WHERE order_id = ? ORDER BY position", (key,))]
        return Order(store=row["store_name"], vendor=row["vendor_name"], date=row["order_date"], items=lines, id=row["id"])

    def list(self, *, store: str | None = None, vendor: str | None = None,
             limit: int = 100, offset: int = 0) -> list[Order]:
        where, parameters = [], []
        for column, table, name in [("store_id", "stores", store), ("vendor_id", "vendors", vendor)]:
            if name is not None:
                where.append(f"{column} IN (SELECT id FROM {table} WHERE name = ?)")
                parameters.append(name)
        return [self.get(key) for key in self._list_ids(where, parameters, limit=limit, offset=offset)]


class TransferRepository(Repository):
    table = "transfers"
    integer_ids = True

    def save(self, transfer: Transfer) -> int:
        with self.session.write():
            key = self._save_header(transfer.id, {"origin_id": self._reference("stores", transfer.origin),
                                                  "destination_id": self._reference("stores", transfer.destination),
                                                  "transfer_date": transfer.transfer_date})
            self.session.execute("DELETE FROM transfer_items WHERE transfer_id = ?", (key,))
            for position, line in enumerate(transfer.transfer_items):
                self.session.execute("INSERT INTO transfer_items VALUES (?, ?, ?, ?)",
                                     (key, position, line.item.id, decimal_text(line.quantity, "Transfer quantity")))
        self.session.assign_id(transfer, key)
        return key

    def get(self, key: int) -> Transfer | None:
        row = self.session.execute(
            "SELECT t.*, o.name AS origin_name, d.name AS destination_name FROM transfers t "
            "JOIN stores o ON o.id = t.origin_id JOIN stores d ON d.id = t.destination_id WHERE t.id = ?",
            (self._key(key),),
        ).fetchone()
        if row is None:
            return None
        lines = [TransferItem(item=self._item(r["item_id"]), quantity=r["quantity"])
                 for r in self.session.execute("SELECT * FROM transfer_items WHERE transfer_id = ? ORDER BY position", (key,))]
        return Transfer(transfer_items=lines, origin=row["origin_name"], destination=row["destination_name"],
                        transfer_date=row["transfer_date"], id=row["id"])

    def list(self, *, origin: str | None = None, destination: str | None = None,
             limit: int = 100, offset: int = 0) -> list[Transfer]:
        where, parameters = [], []
        for column, name in [("origin_id", origin), ("destination_id", destination)]:
            if name is not None:
                where.append(f"{column} IN (SELECT id FROM stores WHERE name = ?)")
                parameters.append(name)
        return [self.get(key) for key in self._list_ids(where, parameters, limit=limit, offset=offset)]


class AuditRepository(Repository):
    table = "audits"
    integer_ids = True

    def save(self, audit: Audit) -> int:
        checked = Audit(audit.store, audit.date, audit.audit_type, audit.auditor)
        with self.session.write():
            key = self._save_header(audit.id, {"store_id": self._reference("stores", checked.store),
                                               "audit_date": audit.date, "audit_type": checked.audit_type,
                                               "auditor": audit.auditor})
            self.session.execute("DELETE FROM audit_items WHERE audit_id = ?", (key,))
            for position, line in enumerate(audit.items):
                self.session.execute("INSERT INTO audit_items VALUES (?, ?, ?, ?)",
                                     (key, position, line.item.id, optional_decimal_text(line.on_hand, "Audit quantity")))
        self.session.assign_id(audit, key)
        return key

    def get(self, key: int) -> Audit | None:
        row = self.session.execute(
            "SELECT a.*, s.name AS store_name FROM audits a JOIN stores s ON s.id = a.store_id WHERE a.id = ?",
            (self._key(key),),
        ).fetchone()
        if row is None:
            return None
        lines = [AuditItem(item=self._item(r["item_id"]), on_hand=r["on_hand"])
                 for r in self.session.execute("SELECT * FROM audit_items WHERE audit_id = ? ORDER BY position", (key,))]
        return Audit(store=row["store_name"], date=row["audit_date"], audit_type=row["audit_type"],
                     auditor=row["auditor"], items=lines, id=row["id"])

    def list(self, *, store: str | None = None, limit: int = 100, offset: int = 0) -> list[Audit]:
        where = ["store_id IN (SELECT id FROM stores WHERE name = ?)"] if store is not None else []
        return [self.get(key) for key in self._list_ids(where, [store] if store is not None else [],
                                                      limit=limit, offset=offset)]


class TaskRepository(Repository):
    table = "tasks"
    integer_ids = True

    def save(self, task: ToDo) -> int:
        checked = ToDo(task.kind, task.title)
        with self.session.write():
            key = self._save_header(task.id, {"kind": checked.kind, "title": required_text(task.title, "Task title"),
                                              "done": flag(task.done, "Done"),
                                              "vendor_id": self._reference("vendors", task.vendor, optional=True),
                                              "store_id": self._reference("stores", task.store, optional=True),
                                              "notes": task.notes, "due_time": task.due_time, "due_at": task.due_at})
        self.session.assign_id(task, key)
        return key

    def get(self, key: int) -> ToDo | None:
        row = self.session.execute(
            "SELECT t.*, s.name AS store_name, v.name AS vendor_name FROM tasks t "
            "LEFT JOIN stores s ON s.id = t.store_id LEFT JOIN vendors v ON v.id = t.vendor_id WHERE t.id = ?",
            (self._key(key),),
        ).fetchone()
        if row is None:
            return None
        return ToDo(id=row["id"], kind=row["kind"], title=row["title"], done=bool(row["done"]),
                    vendor=row["vendor_name"], store=row["store_name"], notes=row["notes"],
                    due_time=row["due_time"], due_at=row["due_at"])

    def list(self, *, done: bool | None = None, store: str | None = None,
             vendor: str | None = None, limit: int = 100, offset: int = 0) -> list[ToDo]:
        where, parameters = [], []
        if done is not None:
            where.append("done = ?")
            parameters.append(flag(done, "Done"))
        for column, table, name in [("store_id", "stores", store), ("vendor_id", "vendors", vendor)]:
            if name is not None:
                where.append(f"{column} IN (SELECT id FROM {table} WHERE name = ?)")
                parameters.append(name)
        return [self.get(key) for key in self._list_ids(where, parameters, limit=limit, offset=offset)]
