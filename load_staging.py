import argparse
from contextlib import closing
import csv
from datetime import datetime
from decimal import Decimal
from getpass import getpass
import hashlib
import io
import json
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
ORDER_COLUMNS = (
    "order_id", "customer_id", "order_status", "order_purchase_timestamp",
    "order_approved_at", "order_delivered_carrier_date",
    "order_delivered_customer_date", "order_estimated_delivery_date",
)
ITEM_COLUMNS = (
    "order_id", "order_item_id", "product_id", "seller_id",
    "shipping_limit_date", "price", "freight_value",
)
COUNTS = """
SELECT (SELECT count(*) FROM staging.orders),
       (SELECT count(*) FROM staging.order_items),
       (SELECT count(*) FROM staging.load_manifest)
"""

def read_snapshot():
    profile = json.loads((ROOT / "profile.json").read_text(encoding="ascii"))
    tables = []
    for table, columns in (("orders", ORDER_COLUMNS), ("order_items", ITEM_COLUMNS)):
        member = f"olist_{table}_dataset.csv"
        with ZipFile(ROOT / "raw" / f"{member}.download") as archive:
            if archive.namelist() != [member]:
                raise ValueError(f"Unexpected members in {member} archive")
            payload = archive.read(member)
        digest = hashlib.sha256(payload).hexdigest()
        if digest != profile[table]["csv_sha256"]:
            raise ValueError(f"Changed snapshot for {table}: {digest}. Replacement is unsupported.")
        reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(next(reader, [])) != columns:
            raise ValueError(f"Unexpected columns in {member}")
        rows = []
        for line, row in enumerate(reader, 2):
            if len(row) != len(columns):
                raise ValueError(f"Unexpected column count in {member}:{line}")
            if table == "orders":
                if any(not row[index].strip() for index in (0, 1, 2, 3, 7)):
                    raise ValueError(f"Required field missing in {member}:{line}")
                rows.append((*row[:3], *(parse_time(value) for value in row[3:])))
            else:
                if any(not value.strip() for value in row):
                    raise ValueError(f"Required field missing in {member}:{line}")
                amounts = tuple(Decimal(value) for value in row[5:])
                if not all(value.is_finite() for value in amounts) or int(row[1]) <= 0:
                    raise ValueError(f"Invalid item sequence or amount in {member}:{line}")
                rows.append((row[0], int(row[1]), row[2], row[3], parse_time(row[4]), *amounts))
        if len(rows) != profile[table]["rows"]:
            raise ValueError(f"Unexpected row count in {member}")
        tables.append((table, columns, digest, rows))

    orders, items = (table[3] for table in tables)
    order_ids = {row[0] for row in orders}
    if len(order_ids) != len(orders) or len({row[:2] for row in items}) != len(items):
        raise ValueError("Snapshot contains duplicate keys")
    if any(row[0] not in order_ids for row in items):
        raise ValueError("Snapshot contains an item referencing a missing order")
    return tables

def parse_time(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S") if value else None

def load(connection, tables, simulate_failure=False):
    from psycopg import sql

    hashes = tuple(table[2] for table in tables)
    counts = tuple(len(table[3]) for table in tables)
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(173850, 1)")
        manifest = cursor.execute(
            "SELECT orders_sha256, items_sha256, orders_count, items_count FROM staging.load_manifest"
        ).fetchone()
        actual = cursor.execute(COUNTS).fetchone()
        if manifest is not None:
            if manifest[:2] != hashes:
                raise ValueError("Changed snapshot already present in staging. Replacement is unsupported.")
            if manifest[2:] != counts or actual != (*counts, 1):
                raise ValueError("Staging counts differ from the loaded snapshot")
            return "already loaded (no-op)"
        if actual != (0, 0, 0):
            raise ValueError("Staging is nonempty without a completed manifest")
        for table, columns, _, rows in tables:
            statement = sql.SQL("COPY staging.{} ({}) FROM STDIN").format(
                sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns))
            )
            with cursor.copy(statement) as copy:
                for row in rows:
                    copy.write_row(row)
        if cursor.execute(COUNTS).fetchone() != (*counts, 0):
            raise ValueError("Staged row counts differ from the validated inputs")
        cursor.execute(
            """INSERT INTO staging.load_manifest
               (orders_sha256, items_sha256, status, orders_count, items_count)
               VALUES (%s, %s, 'completed', %s, %s)""",
            (*hashes, *counts),
        )
        if simulate_failure:
            cursor.execute("SELECT 1 / 0")
    return "loaded"

def prompt_password():
    if not sys.stdin.isatty():
        raise SystemExit("Run from a local terminal for private password entry.")
    if sys.platform == "win32":
        import tkinter as tk
        from tkinter.simpledialog import askstring

        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        try:
            password = askstring(
                "Local PostgreSQL login", "Enter the saved retail_loader password",
                show="*", parent=window,
            )
        finally:
            window.destroy()
    else:
        password = getpass("PostgreSQL password for retail_loader: ")
    if not password:
        raise SystemExit("Login cancelled or blank password.")
    return password

def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--validate-only", action="store_true")
    modes.add_argument("--rollback-test", action="store_true")
    modes.add_argument("--verify", action="store_true")
    modes.add_argument("--acceptance", action="store_true")
    args = parser.parse_args()
    tables = read_snapshot()
    for table, _, digest, rows in tables:
        print(f"{table}: {len(rows)} validated rows, CSV SHA-256 {digest}")
    if args.validate_only:
        return

    import psycopg

    database = "retail_orders_rollback" if args.rollback_test else "retail_orders"
    password = prompt_password()
    def connect(dbname):
        return closing(psycopg.connect(
            host="127.0.0.1", port=5432, dbname=dbname, user="retail_loader",
            password=password, autocommit=True, connect_timeout=5,
        ))

    with connect(database) as connection:
        print(f"Server: {connection.info.server_version}, database: {connection.info.dbname}")
        if args.verify:
            print(json.dumps(verify(connection), indent=2))
        elif args.rollback_test:
            print("Rollback passed:", check_rollback(connection, tables))
        elif args.acceptance:
            first = load(connection, tables)
            before = verify(connection)
            second = load(connection, tables)
            after = verify(connection)
            if second != "already loaded (no-op)" or before != after:
                raise RuntimeError("The repeat load changed staging or its manifest")
            with connect("retail_orders_rollback") as isolated:
                rollback = check_rollback(isolated, tables)
            if verify(connection) != before:
                raise RuntimeError("The isolated rollback test changed production staging")
            check_profile(before, tables)
            report = {
                "server_version": connection.info.server_version,
                "first_load": first,
                "repeat_load": second,
                "unchanged_after_repeat_and_rollback": True,
                "isolated_rollback_counts": rollback,
                "source_csv_sha256": {table[0]: table[2] for table in tables},
                "staging": before,
            }
            output = json.dumps(report, indent=2)
            (ROOT / "staging-verification.json").write_text(output + "\n", encoding="utf-8")
            print(output)
        else:
            print(load(connection, tables))

def check_rollback(connection, tables):
    from psycopg.errors import DivisionByZero

    if connection.execute(COUNTS).fetchone() != (0, 0, 0):
        raise ValueError("Rollback test requires empty isolated staging")
    try:
        load(connection, tables, simulate_failure=True)
    except DivisionByZero:
        counts = connection.execute(COUNTS).fetchone()
        if counts != (0, 0, 0):
            raise RuntimeError("Rollback left rows in the isolated database")
        return dict(zip(("orders", "items", "manifest"), counts))
    raise RuntimeError("The controlled load failure was not reached")

def check_profile(results, tables):
    profile = json.loads((ROOT / "profile.json").read_text(encoding="ascii"))
    order_count, item_count = (len(table[3]) for table in tables)
    missing = profile["orders"]["missing"]
    delivery = profile["delivery"]
    expected = {
        "orders": order_count,
        "items": item_count,
        "unique_order_keys": order_count,
        "unique_item_keys": item_count,
        "missing_order_keys": 0,
        "missing_item_keys": 0,
        "manifest_rows": 1,
        "orphan_items": profile["join"]["item_rows_without_orders"],
        "orders_without_items": profile["join"]["orders_without_items"],
        "missing_approval": missing["order_approved_at"],
        "missing_carrier": missing["order_delivered_carrier_date"],
        "missing_actual": missing["order_delivered_customer_date"],
        "missing_estimate": missing["order_estimated_delivery_date"],
        "delivered_without_actual": delivery["delivered_status_without_actual"],
        "actual_with_other_status": delivery["actual_with_other_status"],
        "actual_before_purchase": delivery["actual_before_purchase"],
        "actual_before_carrier": delivery["actual_before_carrier"],
        "carrier_before_approval": delivery["carrier_before_approval"],
        "estimate_before_purchase": delivery["estimate_calendar_date_before_purchase"],
        "after_estimate": delivery["actual_calendar_date_after_estimate"],
    }
    for name, value in expected.items():
        if results[name] != value:
            raise ValueError(f"{name}: staging has {results[name]}, source profile has {value}")

def verify(connection):
    from psycopg.rows import dict_row
    from psycopg import sql

    with connection.transaction(), connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SET LOCAL DateStyle = 'ISO, YMD'")
        results = cursor.execute((ROOT / "verify_staging.sql").read_text()).fetchone()
        for table, key in (
            ("orders", ("order_id",)),
            ("order_items", ("order_id", "order_item_id")),
            ("load_manifest", ("singleton",)),
        ):
            query = sql.SQL("COPY (SELECT * FROM staging.{} ORDER BY {}) TO STDOUT WITH (FORMAT CSV)").format(
                sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, key))
            )
            digest = hashlib.sha256()
            with cursor.copy(query) as copy:
                for chunk in copy:
                    digest.update(chunk)
            results[f"{table}_content_sha256"] = digest.hexdigest()
    return results

if __name__ == "__main__":
    main()
