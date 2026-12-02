# Craftable synchronization

The first implemented workflow pulls **current orders** into SQLite. Browser
interaction, catalog matching, persistence, and CLI presentation are separate.
The workflow can also replay captured JSON without Selenium or an account.

## Identity and scope

Craftable exposes no usable public domain IDs. Stores, vendors, catalog items,
and orders receive local IDs. Existing catalog IDs are reused rather than replaced.
The configured numeric store routes only tell the browser where to navigate.

The Craftable order table has one current order per **Store + Vendor**, with no
pagination. The database records that pair's imported local order ID in
`order_imports`. Subsequent pulls update the same order, including when its date
changes. This workflow maintains a current snapshot; it does not archive each
revision. It never claims an existing manual order automatically or deletes a
local order because that pair disappears from the source.

## First live run

Install the optional browser dependency and have Chrome available:

```bash
python -m pip install -e ".[craftable]"
```

Copy `config.example.toml` to `purchasing.toml`. Verify the `[craftable.stores]`
navigation settings against the account. Other browser settings live in
`[craftable]`; credentials are read from the named environment variables at run
time and are not stored in TOML or source snapshots.

In PowerShell, set credentials for the current terminal:

```powershell
$env:CRAFTABLE_USERNAME = "your-email"
$credential = Get-Credential -UserName $env:CRAFTABLE_USERNAME -Message "Craftable sign-in"
$env:CRAFTABLE_PASSWORD = $credential.GetNetworkCredential().Password
```

Preview a pull before saving:

```bash
purchasing sync craftable orders --stores Triphammer --dry-run --create-items
```

Then run the import:

```bash
purchasing sync craftable orders --stores Triphammer --create-items
```

Omit `--stores` for all configured stores. Restrict vendors with
`--vendors "Hill & Markes" "US Foods"`. Filters match names without regard to
case or repeated spaces. Browser retrieval uses the same visible table columns
as the original CraftableBot, and re-queries rows after navigation.

Only this explicit live command opens a browser. Startup, help, database commands,
and source-file replay do not. One browser session serves the pull and closes
after completion, authentication failure, or interruption. An unsuccessful login
is reported as a failure; any extra authentication step still needs handling
before unattended operation is possible.

## Catalog matching

For each order line, the workflow:

1. Matches an existing item by vendor plus SKU.
2. Falls back to an exact normalized catalog name or alias.
3. Reports ambiguous matches or conflicting SKU/name matches.
4. Creates a new item only when `--create-items` is present.

New store/vendor names create minimal local master records. Existing contacts,
schedules, vendor settings, item categories, counting units, and purchase
conversions are retained. Newly observed store relationships have unknown stock,
not zero stock. A new vendor SKU relationship retains its observed price and date;
existing source metadata is not overwritten by an order pull.

The `--create-items` option bootstraps catalog records for ordered items; it is
not a full catalog import. New records require subsequent counting-unit and
purchase-conversion setup. Pack-size text is preserved on the order line without
assuming it is a counting unit or conversion. SKU strings retain leading zeroes.
Quantities and prices use Decimal; an explicit source line total of zero remains
zero. Malformed lines fail the whole order instead of disappearing from the import.

## Logging

Logs go to `~/.purchasing-automation/logs/purchasing.log` by default. Run
`purchasing logs --status` to see the configured absolute path. Browser retrieval
failures include the store/vendor context and full tracebacks in the file.
Synchronization logs also record failed download results and the final summary.

For more detail, update the existing sections in `purchasing.toml`:

```toml
[paths]
log_file = "./logs/purchasing.log"

[logging]
level = "DEBUG"
console_enabled = false
```

Relative log paths resolve against the configuration file. File logs rotate at
about 2 MB with three backups by default. Set `console_enabled = true` to display
live logs in the terminal as well. Command results and error messages remain visible.

## Transactions and reports

Each order and its new catalog/master records save in one transaction. A failed
order rolls back completely; independent orders continue. Downloading and source
validation happen outside database transactions. Reports distinguish `created`,
`updated`, `unchanged`, `empty`, and `failed`. Any failure gives the CLI exit code 1.
Missing source orders are `empty`, not failed downloads.

A dry run performs matching/validation but does not save purchasing records,
import bindings, or snapshots. Normal application startup can still initialize the
database and logs. Each dry-run order is evaluated against the saved catalog, so
new-item counts are per-order estimates rather than a deduplicated batch total.

## Captures and replay

Every successfully read live order is captured before catalog matching, including
orders whose database import later fails. The result shows the capture path. By
default these files go to `<data_dir>/craftable/snapshots`; override this with
`paths.craftable_snapshots`. Captures contain order data and no credentials. They
remain available until removed by the operator.

Replay a capture through the same workflow:

```bash
purchasing sync craftable orders --from-file /path/to/order-capture.json --dry-run
```

Try the included fictional example against a test database:

```bash
purchasing --config /path/to/test-settings.toml sync craftable orders --from-file examples/craftable-orders.json --create-items
```

Source JSON has an `orders` array. Each order has `store`, `vendor`, `date`, and
`items`; each line has `name`, string `sku`, `quantity`, and `price`. Optional
`extended_price` preserves the source total; optional `pack_size` preserves its
display text. Numbers may be JSON numbers or numeric strings. Accepted date
formats are `YYYY-MM-DD`, `YYYYMMDD`, and `MM/DD/YYYY`. A source file with duplicate
Store + Vendor pairs rejects those pairs rather than choosing a record.

File replay opens no browser and generates no additional captures.

## Code and next readers

| Module | Responsibility |
| --- | --- |
| `integrations/craftable/browser.py` | Login, current-order table navigation, visible field extraction |
| `integrations/craftable/config.py` | Validated navigation and credential-variable settings |
| `integrations/craftable/records.py` | Typed source records and strict number/date parsing |
| `integrations/craftable/sources.py` | Retrieval contract and JSON replay |
| `orchestration/catalog.py` | Match or create local catalog identities and relationships |
| `orchestration/craftable.py` | Coordinate downloads, captures, per-order transactions, and reports |
| `database/repositories/imports.py` | Persist imported current Store + Vendor bindings |
| `commands/sync.py` | Parse CLI options and render the workflow report |

Full store/vendor/item catalog extraction, audit import, transfer retrieval,
task generation, and PDF attachment downloads are not implemented by this first
workflow. They need their own readers/workflows; the existing audit Excel reader
is a useful next integration. The current code never submits transfers, deletes
Craftable orders, or places vendor orders.

The test suite covers real SQLite imports, migrations, repeat runs, rollback,
matching conflicts, captures/replay, command behavior, and browser DOM doubles.
Live selectors still require validation against the current Craftable interface.
