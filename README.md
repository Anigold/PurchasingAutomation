# PurchasingAutomation

A Python toolkit for purchasing and inventory automations, with independent
domain models, logging, and a command framework with a terminal interface.
Craftable, vendor ordering, and email integrations connect as separate services.

## Install and run

Requires Python 3.11 or newer. From the repository directory:

```bash
python -m venv .venv
```

Activate the environment:

```bash
# Linux / macOS
source .venv/bin/activate
```

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
```

Then install and start:

```bash
python -m pip install -e .
purchasing
```

`python -m purchasing_automation` starts the same application. The interactive
interface has a console pane, a details pane, and a command field. Narrow
terminals show details in the console so output remains accessible.

| Control | Action |
| --- | --- |
| Tab | Complete commands, flags, and values |
| Up / Down in the command field | Recall command history |
| F6 / F7 / F8 | Focus console / details / command field |
| Ctrl-L | Clear the console |
| Ctrl-C | Clear an unsubmitted command |
| Ctrl-Q / Ctrl-D | Exit; wait for a running command to finish |

Commands run sequentially in a worker thread, keeping the panels responsive.
Ctrl-Q during a command waits for completion before registered resources are
closed. Forced cancellation of synchronous browser operations is not included.

## Available commands

| Command | Purpose |
| --- | --- |
| `help` | List registered commands |
| `help <command>` | Show a command's usage and options |
| `about` | Show version, paths, and connected service names |
| `logs [--lines N]` | Show recent lines from the current log file in Details |
| `logs --status` | Show log location, levels, rotation settings, and session ID |
| `clear [console\|details\|both]` | Clear panels; defaults to both |
| `exit` / `quit` | End the session |

Commands also run individually, with ordinary stdout/stderr and exit statuses:

```bash
purchasing about
purchasing help clear
purchasing about --help
purchasing --plain
```

Place application options such as `--plain` and `--config` before the command.
Piped input automatically uses a plain, prompt-free loop. Command errors return
status 1, argument/usage errors return 2, and successful commands return 0. A
plain session returns the last command's status. Errors do not end an interactive
session. Quote names containing spaces: `--vendor "Hill & Markes"`.

## Configuration

Copy `config.example.toml` to `purchasing.toml`, or select a file explicitly:

```bash
purchasing --config /path/to/settings.toml
```

Configuration selection, in order:

1. `--config` / `-c`.
2. The `PURCHASING_CONFIG` environment variable.
3. `purchasing.toml` in the current directory.
4. Built-in defaults when no file was selected or found.

Relative paths resolve against the selected configuration file's directory.
By default, data is under `~/.purchasing-automation`, history is `history`, and
logs are `logs/purchasing.log` within that directory. History can be disabled in
configuration. Startup creates directories only when needed; importing or
constructing the CLI does not write files. Local configuration and runtime data
are excluded from Git.

`load_config()` returns an `AppConfig` with separate `cli` and `logging`
configurations. `CLIConfig` owns only command input and terminal settings;
`LoggingConfig` owns log destinations, levels, and rotation. The application
loader maps the existing TOML sections and paths into these two configurations.

## Domains

The independent `purchasing_automation.domain` package brings over the operational
models from [WorkBot/main](https://github.com/Anigold/RandomStuff/tree/305fe4545a6ba425be1776fe7694520d85d0c121/WorkBot/main/backend/domain).
It contains data models and pure business operations; services and adapters can
use them from a CLI, script, or another application.

| Domain | Public models / operations |
| --- | --- |
| Orders | `Order`, `OrderItem`, `OrderCombiner`, `CombinedOrdersData` |
| Items | `Item`, `StoreItemInfo`, `VendorItemInfo` |
| Vendors | `Vendor`, `ContactInfo`, `OrderingInfo`, `ScheduleEntry` |
| Stores | `Store`, `StoreContact` |
| Transfers | `Transfer`, `TransferItem`, `order_to_transfer` |
| Audits | `Audit`, `AuditItem`, `AUDIT_TYPES` |
| Work tasks | `ToDo`, `ToDoKind` |

Items retain category/subcategory, counting units, aliases, inventory flags,
store quantities, and multiple vendor sources. Vendors retain contact and
ordering details, delivery schedules, minimums, and per-store vendor identifiers.

```python
from decimal import Decimal
from purchasing_automation.domain import AuditItem, Item, Order, OrderItem, order_to_transfer

flour = Item(id="FLOUR", name="Flour", count_unit="lb")

order = Order(
    store="Triphammer",
    vendor="Commissary",
    date="2026-12-02",
    items=[OrderItem(item=flour, sku="VENDOR-FLOUR", quantity="1.5", cost_per="12.40")],
)
assert order.total_cost == Decimal("18.60")

transfer = order_to_transfer(order, origin="Bakery")
assert transfer.destination == "Triphammer"
assert transfer.transfer_items[0].item is flour

count = AuditItem(item=flour, on_hand="0")
assert count.item_name == "Flour"
assert count.count_unit == "lb"
```

`OrderItem`, `TransferItem`, and `AuditItem` use composition: each requires an
`Item` instance as its first argument (or `item=`). They retain that exact
reference and own only their operational data: vendor SKU and pricing, transfer
quantity, or audit count. All three expose read-only `item_id` and `name` views;
audits also expose `item_name` and `count_unit` from the catalog item. Update
catalog data through `.item`; changes are visible in every line wrapping it.
Item IDs, names, and supplied counting units must be nonblank strings and are
trimmed on construction and assignment. A missing counting unit remains `None`.
Replacing `.item` requires another `Item` instance. Numeric validation applies
on both construction and assignment for order, transfer, and audit values.

This changes the line constructors: replace
`OrderItem(sku, name, quantity, cost_per)` with
`OrderItem(item, sku, quantity, cost_per)`, `TransferItem(name, quantity)` with
`TransferItem(item, quantity)`, and `AuditItem(item_name, count_unit, on_hand)`
with `AuditItem(item, on_hand)`. Adapters must resolve the catalog `Item` before
constructing a line; vendor SKUs remain separate from catalog IDs.
`StoreItemInfo` and `VendorItemInfo` remain metadata held by `Item`.

Prices and fractional quantities accept Decimal, strings, integers, and floats and are normalized
to finite Decimal values. An omitted order-line total follows quantity × price
as those values change. An explicit total, including zero, preserves the amount
reported by the source; assigning `None` restores calculated pricing. Order
totals are derived from current lines instead of a cached initialization value.
Signed quantities and prices can represent returns or credits. Currency rounding
is left to the relevant vendor/export adapter.

`OrderCombiner.combine(orders)` builds the familiar item/store quantity matrix
for a single vendor, grouping by catalog item ID and displaying item names.
Distinct IDs with identical names stay separate; conflicting names for the same
ID are rejected. The caller supplies compatible purchase units for an item.
`Vendor.minimums_met(value=..., cases=...)` reports both minimums without blocking
submission; the application supplies the applicable case count. Transfer
conversion takes an explicit origin and creates new transfer lines with
independent quantities and shared catalog Item references.

Audit types remain FULL/PARTIAL, and an uncounted quantity (`None` or blank input)
stays distinct from an explicit zero. Dates, cutoff times, and task due times
retain the legacy string fields so format parsing remains with adapters. Vendor
task keys merge by vendor/store; custom task keys also include the title.

The package imports only the Python standard library and other domain modules.
It creates no files, log handlers, browser sessions, or database connections.

## Logging

Logging is an independent subsystem in `purchasing_automation.logging`, alongside
the `cli` package. It can run in a script or background service without importing
the CLI, application configuration, or terminal dependencies. Each session
has an ID, and log records include timestamps, severity, and the component name.
The file also includes source filenames, line numbers, and full exception
tracebacks. Command lifecycle records include the command name, exit status,
and elapsed time; raw command argument lists are not recorded.

INFO, WARNING, and ERROR messages appear live in the Console panel, including
messages produced by automation worker threads. Console updates are delivered
on the UI thread. In plain and single-command modes, logs go to stderr while
command output stays on stdout. Full tracebacks are kept in the file.

The existing `logging.level` setting controls file verbosity. Console verbosity
and file rotation are configured independently:

```toml
[logging]
level = "DEBUG"
console_level = "INFO"
max_bytes = 2000000
backup_count = 3
```

Both levels default to INFO. Supported levels are DEBUG, INFO, WARNING, ERROR,
and CRITICAL, with case-insensitive configuration. Rotation defaults to about
2 MB per file with three backups (`purchasing.log.1` through `.3`). Size and
backup count must be positive integers. Change the settings and restart the CLI
to apply them. The log path remains configurable as `paths.log_file`.

Use `logs` for the most recent 100 lines, `logs --lines 30` for a shorter view,
or `logs --status` to check the active configuration. The viewer reads the
current file, including multiline tracebacks; older rotated files stay on disk.
It accepts 1–1000 lines.

Commands can use the logger already supplied through their context:

```python
self.context.logger.info("Downloading store orders")
self.context.logger.warning("Vendor minimum has not been met")
```

Services can use a named logger without knowing about the CLI:

```python
from purchasing_automation.logging import get_logger

logger = get_logger(__name__)

def download_orders(client):
    logger.info("Starting order download")
    try:
        return client.download()
    except Exception:
        logger.exception("Order download failed")
        raise
```

Getting a logger creates no files and adds no handlers. A headless application can
configure and own logging directly:

```python
from pathlib import Path
from purchasing_automation.logging import LoggingConfig, LogManager

with LogManager(LoggingConfig(file=Path("logs/jobs.log"))) as logging_service:
    logger = logging_service.get_logger("scheduled_job")
    logger.info("Job started")
```

The purchasing application owns the logging lifecycle. The CLI receives a
standard Python logger and an optional `ConsoleMessageSource`, whose only method
is a scoped `subscribe(listener)` operation. The terminal subscribes to these
messages while running and schedules display updates on the UI thread. Other
message sources can use the same interface.

The `logs` command lives in the application's `commands/` package and uses the
injected `logging` service. The reusable CLI's built-in commands cover help,
application information, clearing panels, and exit. Closing the CLI removes its
display subscription and leaves the application-owned logging service running.

For an interactive application, wire the two independent systems at startup:

```python
from purchasing_automation.application import create_cli
from purchasing_automation.config import load_config
from purchasing_automation.logging import LogManager

config = load_config()
with LogManager(config.logging) as logging_service:
    with create_cli(
        config.cli,
        services={"logging": logging_service},
        logger=logging_service.get_logger("cli"),
    ) as cli:
        cli.start(console_messages=logging_service)
```

The outer context closes logging after CLI resource cleanup. Repeated starts of
the same manager do not duplicate records; a second active manager is rejected.
`logging_setup.py` retains compatibility imports for the logging API; all
implementation and logging configuration live in the `logging/` package.

## Add an automation command

Create a module under `src/purchasing_automation/commands/`, optionally in a
nested package with an `__init__.py`. The loader finds concrete `Command`
subclasses automatically. Command names and aliases must be unique; a collision
fails clearly instead of replacing another command.

The familiar methods are `arguments()`, `autocomplete()`, and `command()`.
`arguments()` provides a parser that returns help and errors safely to the CLI;
`autocomplete()` is optional. Use an empty flag string for positional completion.

Example command (requires an `orders` service supplied by the application):

```python
from purchasing_automation.cli import Command, CommandResult


class DownloadOrders(Command):
    name = "download_orders"
    description = "Download orders for selected stores."

    def arguments(self):
        parser = super().arguments()
        parser.add_argument("--stores", nargs="+", required=True)
        return parser

    def autocomplete(self, flag, text):
        if flag == "--stores":
            return self.context.service("orders").store_names()
        return []

    def command(self, args):
        parsed = self.arguments().parse_args(args)
        orders = self.context.service("orders").download(parsed.stores)
        return CommandResult.table(
            columns=["Store", "Vendor", "Date"],
            rows=[[order.store, order.vendor, order.date] for order in orders],
            title="Downloaded orders",
            summary=f"Downloaded {len(orders)} order(s).",
        )
```

Keep browser, file, and purchasing logic inside services. Commands parse input,
call a service, and return `CommandResult` (or `None`); they should not print or
manipulate terminal widgets. Results support text, lists, tables, objects, and
errors, with console/details/both targets. `replace_side_panel=False` appends
instead of replacing existing details.

Wire real dependencies in `application.py`, or supply them programmatically:

```python
from purchasing_automation.application import create_cli


def run(orders_service):
    with create_cli(services={"orders": orders_service}) as cli:
        # Register cleanup only for resources this application owns.
        cli.register_cleanup(orders_service.close)
        return cli.start()
```

`cli.execute(name, args)` accepts already-separated argument tokens;
`cli.handle_command(text)` parses interactive quoting. Both return a result
without rendering it. Cleanup hooks run once in reverse registration order;
failures are logged, and remaining hooks still run.

## Code map

| Module | Responsibility |
| --- | --- |
| `cli/cli.py` | Custom `CLI` class: dispatch, error boundaries, resource lifecycle |
| `cli/command.py` | Command contract and safe argument parser |
| `cli/context.py` | Explicit service dependencies and shared session state |
| `cli/config.py` | CLI presentation and history settings |
| `cli/console.py` | Generic input for messages from external services |
| `cli/registry.py` | Command registration and recursive package discovery |
| `cli/result.py` | Structured results |
| `cli/completion.py` | Command, flag, choice, and quoted-value completion |
| `cli/rendering.py` | Tables and other result formatting |
| `cli/terminal.py` | Panel interface and plain prompt |
| `cli/builtins/` | General CLI commands |
| `commands/` | Application command adapters, including the `logs` viewer |
| `domain/` | Independent orders, items, vendors, stores, transfers, audits, and tasks |
| `application.py` | Application wiring |
| `config.py` | Application configuration; composes CLI and logging settings |
| `logging/config.py` | Independent log destinations, levels, and rotation settings |
| `logging/manager.py` | Named loggers, rotating files, session IDs, and message subscriptions |

## Tests

After installing the package:

```bash
python -m unittest discover -s tests -v
```

Tests exercise domain calculations and conversions, discovery, dependency injection,
malformed arguments, quoted-name completion, configuration, result rendering,
shutdown, and actual terminal input
through a simulated terminal. Isolation tests run each subsystem with imports of
the other blocked, and verify that CLI shutdown leaves logging running. Tests
do not contact Craftable, vendors, or email.
