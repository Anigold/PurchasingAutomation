"""CLI adapter for synchronization; workflows return presentation-free reports."""

from dataclasses import replace
from pathlib import Path

from ..cli import Command, CommandResult


class SyncCommand(Command):
    name = "sync"
    description = "Synchronize current Craftable orders with the local database."
    group = "Synchronization"

    def arguments(self):
        parser = super().arguments()
        parser.add_argument("source", choices=["craftable"])
        parser.add_argument("domain", nargs="?", choices=["orders"], default="orders")
        parser.add_argument("--stores", nargs="+", help="Stores to pull; defaults to all configured/source stores.")
        parser.add_argument("--vendors", nargs="+", help="Vendors to pull; defaults to all available current orders.")
        parser.add_argument("--from-file", type=Path, help="Replay a source JSON file without opening a browser.")
        parser.add_argument("--create-items", action="store_true", help="Create unmatched catalog items with local IDs.")
        parser.add_argument("--dry-run", action="store_true", help="Resolve and validate without saving purchasing data or snapshots.")
        return parser

    def autocomplete(self, flag, text):
        if flag == "--stores":
            return self.context.service("craftable_sync").store_names()
        return []

    def command(self, args):
        parsed = self.arguments().parse_args(args)
        report = self.context.service("craftable_sync").sync_orders(
            stores=parsed.stores or (), vendors=parsed.vendors or (), from_file=parsed.from_file,
            create_items=parsed.create_items, dry_run=parsed.dry_run)
        result = CommandResult.table(
            columns=["Store", "Vendor", "Status", "Order ID", "Details"],
            rows=[[row.store, row.vendor, row.status, row.order_id or "", row.message + (
                f" Snapshot: {row.snapshot}" if row.snapshot is not None else "")] for row in report.results],
            title="Craftable order synchronization", summary=report.summary)
        return replace(result, exit_code=report.exit_code)
