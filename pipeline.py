"""Validated, repeatable CSV-to-database imports for a sample orders schema."""

import argparse
import csv
import json
import os
import sqlite3
import sys
from dataclasses import dataclass, field, asdict
from datetime import date
from pathlib import Path
import re


FIELDS = ("order_id", "order_date", "customer", "quantity", "unit_price")
SCHEMA = """CREATE TABLE IF NOT EXISTS csv_orders (
    order_id TEXT PRIMARY KEY,
    order_date DATE NOT NULL,
    customer TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_cents BIGINT NOT NULL CHECK (unit_price_cents >= 0)
)"""


@dataclass
class Report:
    files: int = 0
    rows: int = 0
    inserted: int = 0
    duplicates: int = 0
    conflicts: int = 0
    rejected: int = 0
    dry_run: bool = False
    issues: list = field(default_factory=list)


def validate(row):
    if None in row or any(row.get(k) is None for k in FIELDS):
        raise ValueError("wrong column count")
    order_id, order_date, customer, quantity, price = (row[k].strip() for k in FIELDS)
    if not order_id or len(order_id) > 100:
        raise ValueError("invalid order_id")
    if not customer or len(customer) > 250:
        raise ValueError("invalid customer")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", order_date):
        raise ValueError("order_date must use YYYY-MM-DD")
    try:
        day = date.fromisoformat(order_date)
    except ValueError:
        raise ValueError("invalid order_date") from None
    if not re.fullmatch(r"[0-9]{1,10}", quantity) or not 1 <= int(quantity) <= 2147483647:
        raise ValueError("quantity must be a positive 32-bit integer")
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", price):
        raise ValueError("unit_price must have zero to two decimal places and be nonnegative")
    whole, _, fraction = price.partition(".")
    cents = int(whole) * 100 + int(fraction.ljust(2, '0') or '0')
    if any('\x00' in value for value in (order_id, customer)):
        raise ValueError("text contains a NUL character")
    return (order_id, day.isoformat(), customer, int(quantity), cents)


def input_files(path):
    path = Path(path)
    if path.is_file() and path.suffix.lower() == ".csv":
        return [path]
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".csv")
        if files:
            return files
    raise ValueError("input must be a CSV file or a directory containing CSV files")


def read_rows(paths, report):
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames is None or len(reader.fieldnames) != len(FIELDS) or set(reader.fieldnames) != set(FIELDS):
                raise ValueError(f"{path.name}: expected columns {', '.join(FIELDS)}")
            report.files += 1
            for row in reader:
                report.rows += 1
                try:
                    yield path.name, reader.line_num, validate(row)
                except ValueError as exc:
                    report.rejected += 1
                    report.issues.append({"file": path.name, "line": reader.line_num, "reason": str(exc)})


def load(paths, connection, backend, dry_run=False):
    """One transaction per run; skip invalid rows, never overwrite existing IDs."""
    report = Report(dry_run=dry_run)
    mark = "%s" if backend == "postgres" else "?"
    cursor = connection.cursor()
    try:
        # Explicitly begin in SQLite so creation and inserts roll back together.
        if backend == "sqlite":
            cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(SCHEMA)
        for filename, line, values in read_rows(paths, report):
            cursor.execute(
                "INSERT INTO csv_orders (order_id, order_date, customer, quantity, unit_price_cents) "
                f"VALUES ({', '.join([mark] * 5)}) ON CONFLICT (order_id) DO NOTHING",
                values,
            )
            if cursor.rowcount == 1:
                report.inserted += 1
                continue
            cursor.execute(f"SELECT order_id, order_date, customer, quantity, unit_price_cents FROM csv_orders WHERE order_id = {mark}", (values[0],))
            previous = cursor.fetchone()
            if previous is not None and (previous[0], str(previous[1]), *previous[2:]) == values:
                report.duplicates += 1
            else:
                report.conflicts += 1
                report.issues.append({"file": filename, "line": line, "reason": "order_id already exists with different values"})
        if dry_run:
            connection.rollback()
        else:
            connection.commit()
        return report
    except BaseException:
        connection.rollback()
        raise
    finally:
        cursor.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="CSV file or folder of CSV files")
    targets = parser.add_mutually_exclusive_group(required=True)
    targets.add_argument("--sqlite", type=Path, help="local SQLite database for a demo")
    targets.add_argument("--postgres", action="store_true", help="use PostgreSQL via DATABASE_URL")
    parser.add_argument("--dry-run", action="store_true", help="validate and simulate without committing")
    args = parser.parse_args(argv)
    connection = None
    try:
        paths = input_files(args.input)
        if args.postgres:
            try:
                import psycopg
            except ImportError:
                raise ValueError("install PostgreSQL support: python -m pip install -r requirements.txt") from None
            dsn = os.environ.get("DATABASE_URL")
            if not dsn:
                raise ValueError("DATABASE_URL must be set")
            connection = psycopg.connect(dsn)
            backend = "postgres"
        else:
            connection = sqlite3.connect(args.sqlite)
            backend = "sqlite"
        report = load(paths, connection, backend, args.dry_run)
        print(json.dumps(asdict(report), indent=2))
        return 2 if report.rejected or report.conflicts else 0
    except (ValueError, OSError, csv.Error, sqlite3.Error) as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        # Do not expose a database connection string, credentials or row data.
        print(f"Import failed: {type(exc).__name__}; check database connectivity and schema.", file=sys.stderr)
        return 1
    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    sys.exit(main())
