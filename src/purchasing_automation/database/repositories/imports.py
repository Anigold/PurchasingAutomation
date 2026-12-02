"""Remember locally generated order IDs by source and current store/vendor pair."""

from ...domain import Order
from ...domain._values import required_text
from .base import Repository, record_id


class OrderImportRepository(Repository):
    def get_order(self, source: str, store: str, vendor: str) -> Order | None:
        row = self.session.execute(
            "SELECT i.order_id FROM order_imports i "
            "JOIN stores s ON s.id = i.store_id JOIN vendors v ON v.id = i.vendor_id "
            "WHERE i.source = ? AND s.name = ? AND v.name = ?",
            (required_text(source, "Import source"), store, vendor),
        ).fetchone()
        return None if row is None else self.session.orders.get(row["order_id"])

    def bind(self, source: str, order: Order) -> None:
        """Bind only a saved order; this does not claim a manual order implicitly."""
        key = record_id(order.id)
        source = required_text(source, "Import source")
        with self.session.write():
            row = self.session.execute("SELECT store_id, vendor_id FROM orders WHERE id = ?", (key,)).fetchone()
            if row is None:
                raise ValueError("Save the order before binding its import identity.")
            self.session.execute(
                "INSERT INTO order_imports VALUES (?, ?, ?, ?) "
                "ON CONFLICT(source, store_id, vendor_id) DO UPDATE SET order_id = excluded.order_id",
                (source, row["store_id"], row["vendor_id"], key),
            )
