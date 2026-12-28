# CSV Database Pipeline

[![Tests](https://github.com/Yen-zo/csv-db-pipeline/actions/workflows/test.yml/badge.svg)](https://github.com/Yen-zo/csv-db-pipeline/actions/workflows/test.yml)

A small, auditable Python ingestion tool that turns daily CSV exports into validated database records. Built as an independent portfolio project using fictional order data; not a completed client engagement. The implementation was developed with AI assistance and validated using automated tests.

## What it demonstrates

- Reads a single CSV or every CSV in a directory in filename order.
- Validates a known schema, calendar dates, positive quantities and prices.
- Stores prices as integer cents rather than floating-point numbers.
- Inserts new records through parameterized SQL, skips identical records on repeat runs, and reports conflicting records without overwriting them.
- Rolls back the entire import if a file is unreadable, malformed, has an incorrect header, or a database operation fails.
- Supports a dry run, with all database changes rolled back.
- Emits a JSON summary, including row locations and validation errors instead of full customer records.
- Runs against PostgreSQL; also offers a dependency-free SQLite demo.

## Pipeline

```mermaid
flowchart LR
    A[Daily CSV exports] --> B[Header and row validation]
    B -->|Invalid row| R[Issue report]
    B -->|Valid row| C[Transactional database insert]
    C -->|Existing ID| D[Duplicate or conflict classification]
    C -->|New ID| E[(Database)]
    D --> R
    E --> F[JSON import summary]
    R --> F
```

## Quick demo (no database server needed)

Requires Python 3.10 or later. From the project directory:

```sh
python pipeline.py examples/orders.csv --sqlite demo.db --dry-run
python pipeline.py examples/orders.csv --sqlite demo.db
python pipeline.py examples/orders.csv --sqlite demo.db
python -m unittest discover -s tests -v
```

The example intentionally includes validation and duplicate cases. On the first real run, it inserts **3** of 6 rows, skips **1** exact duplicate, flags **1** conflict and rejects **1** invalid row. On a repeat run, it inserts **0** new rows. Dry-run `inserted` means *would insert*, not committed records. Exit code 2 is expected for this intentionally mixed-quality example.

Inspect the results in Python:

```sh
python -c "import sqlite3; c=sqlite3.connect('demo.db'); print(c.execute('SELECT * FROM csv_orders ORDER BY order_id').fetchall()); c.close()"
```

## PostgreSQL setup

Use an existing database you are authorized to write to, or start the optional local PostgreSQL 16 container using Docker Compose:

```sh
docker compose up -d --wait
python -m pip install -r requirements.txt
```

Set a connection URL using your environment variables. The example below is the **local demo container only**, not a production credential.

PowerShell:

```powershell
$env:DATABASE_URL = 'postgresql://pipeline:local-demo-only@localhost:55432/pipeline'
python pipeline.py examples/orders.csv --postgres --dry-run
python pipeline.py examples/orders.csv --postgres
```

Bash:

```sh
export DATABASE_URL='postgresql://pipeline:local-demo-only@localhost:55432/pipeline'
python pipeline.py examples/orders.csv --postgres --dry-run
python pipeline.py examples/orders.csv --postgres
```

The pipeline creates `csv_orders` if it does not exist. The database user must have appropriate permissions. In production, provision the table as a separate deployment step and restrict the runtime user's grants to the minimum needed. Do not commit database URLs or real datasets.

## Schedule a daily import

Create an `incoming` directory and a `reports` directory, and use your operating system's scheduler to run the command each day under a user with the correct database access. Configure the `DATABASE_URL` securely in that environment. Use an absolute Python executable path in the scheduler if necessary.

Example PowerShell scheduled command body (run from the project directory):

```powershell
$date = Get-Date -Format 'yyyy-MM-dd_HHmmss'
python pipeline.py incoming --postgres > "reports/import-$date.json" 2> "reports/import-$date.err"
exit $LASTEXITCODE
```

Example exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Completed; no rejected or conflicting records |
| 1 | Fatal error; database transaction rolled back |
| 2 | Completed with row-level issues; valid rows committed unless dry run |

Set up your scheduler to notify an operator for a nonzero exit code. Files are intentionally not removed or moved after import. Reprocessing previously imported files is safe for unchanged records. Move reviewed files to an archive using your organization's retention process.

## Example data contract

| Column | Type and validation |
| --- | --- |
| `order_id` | Nonblank text, up to 100 characters; unique database key |
| `order_date` | ISO calendar date, `YYYY-MM-DD` |
| `customer` | Nonblank text, up to 250 characters |
| `quantity` | Positive integer (32-bit) |
| `unit_price` | Nonnegative price, up to two decimal places, stored as cents |

The importer accepts UTF-8 (including UTF-8 BOM) comma-separated files with headers. Columns may appear in any order, but names must match the schema exactly. Extra or missing values are rejected. The first valid record for an ID wins; later records with changed values are flagged for review, not updated automatically.

## Run PostgreSQL integration tests

PostgreSQL tests use a unique temporary schema per test. Use only a disposable test database and a role allowed to create schemas. For the local Compose service on PowerShell:

```powershell
$env:TEST_DATABASE_URL = 'postgresql://pipeline:local-demo-only@localhost:55432/pipeline'
python -m unittest discover -s tests -v
```

GitHub Actions runs the same tests with PostgreSQL 16. Without `TEST_DATABASE_URL`, the integration cases are explicitly skipped. Verified in [GitHub Actions run #1](https://github.com/Yen-zo/csv-db-pipeline/actions/runs/52243484673): all 10 tests passed, including all four PostgreSQL 16 integration tests, with no skips.

## Design decisions and limits

- This is a demonstrator for one fictional orders schema, not a universal CSV mapping application. For a client, field mapping, business keys, duplicate rules and destination columns must be agreed first.
- All input files in a run share one transaction; this is useful for modest daily batches. Large datasets would need chunking, staging tables, bulk loading and bounded report storage.
- Rejected rows remain in their original source file. This tool does not silently correct invalid data or export raw rejected records into an unsecured log.
- The dry run may create an empty SQLite file if one did not exist, but it rolls back table creation and record changes.
- The code does not install a scheduler, provide a web dashboard, send alerts, or implement automated file retention. Those can be added for a specific customer.

## Repository contents

```text
pipeline.py                 CLI, validation and transactional ingestion
examples/orders.csv         Fictional test input
tests/test_pipeline.py      Unit and database integration cases
requirements.txt            PostgreSQL adapter
compose.yaml                 Optional local PostgreSQL service
.github/workflows/test.yml   Continuous integration
```
