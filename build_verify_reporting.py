"""Build the order summary and verify it against the local staging snapshot."""
import argparse
from contextlib import closing
from datetime import datetime
from getpass import getpass
import hashlib
import json
from pathlib import Path
import sys

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent
MODEL = (ROOT / "order_summary.sql").read_text(encoding="ascii")
QUALITY = (ROOT / "verify_reporting.sql").read_text(encoding="ascii")
EXAMPLES = (ROOT / "reporting_examples.sql").read_text(encoding="ascii")
KEYS = {
    "orders": ("order_id",),
    "order_items": ("order_id", "order_item_id"),
    "load_manifest": ("singleton",),
}

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def password_prompt():
    if sys.platform != "win32":
        return getpass("Local PostgreSQL owner password: ")
    import tkinter as tk
    from tkinter.simpledialog import askstring

    window = tk.Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    try:
        return askstring("Local PostgreSQL reporting", "Enter the postgres password",
                         show="*", parent=window)
    finally:
        window.destroy()

def connect(database, password):
    return closing(psycopg.connect(
        host="127.0.0.1", port=5432, dbname=database, user="postgres",
        password=password, connect_timeout=5, autocommit=True, row_factory=dict_row,
    ))

def reader(connection):
    # No membership or object grant is persisted. The owner identity is used for DDL.
    connection.execute("SET LOCAL ROLE pg_read_all_data")
    connection.execute("SET LOCAL DateStyle = 'ISO, YMD'")
    connection.execute("SET LOCAL TimeZone = 'Asia/Colombo'")

def snapshot(connection, schema):
    evidence = {}
    with connection.cursor() as cursor:
        for table, key in KEYS.items():
            relation = sql.Identifier(schema, table)
            count = cursor.execute(
                sql.SQL("SELECT count(*) AS n FROM {}").format(relation)
            ).fetchone()["n"]
            copy = sql.SQL("COPY (SELECT * FROM {} ORDER BY {}) TO STDOUT WITH (FORMAT CSV)").format(
                relation, sql.SQL(", ").join(map(sql.Identifier, key)),
            )
            digest = hashlib.sha256()
            with cursor.copy(copy) as output:
                for chunk in output:
                    digest.update(chunk)
            evidence[table] = {"rows": count, "sha256": digest.hexdigest()}
    return evidence

def rollback_snapshot(password):
    with connect("retail_orders_rollback", password) as connection, connection.transaction():
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        reader(connection)
        require(connection.execute("SELECT current_database() AS db").fetchone()["db"]
                == "retail_orders_rollback", "Unexpected rollback database")
        empty = snapshot(connection, "staging")
        present = connection.execute("SELECT to_regnamespace('staging_first_load') IS NOT NULL AS present").fetchone()
        retained = snapshot(connection, "staging_first_load") if present["present"] else None
    require(all(result["rows"] == 0 for result in empty.values()), "Original rollback staging is nonempty")
    return {"rollback_staging": empty, "retained_first_load": retained}

def check_fixture(connection):
    fixture = (ROOT / "reporting_fixture.sql").read_text(encoding="ascii")
    model = MODEL.replace("staging.order_items", "fixture_items").replace("staging.orders", "fixture_orders")
    query = f"""
    WITH {fixture},
    summary AS ({model}),
    actual AS (
        SELECT order_id, delivery_comparison_eligible, is_late_against_estimate,
               delivery_days_vs_estimate, missing_actual_delivery, missing_estimated_delivery,
               delivered_without_actual, actual_with_other_status, actual_before_purchase,
               actual_before_carrier, carrier_before_approval, estimate_before_purchase,
               item_count, distinct_seller_count, has_items, item_value, freight_value
        FROM summary
    )
    SELECT * FROM (TABLE actual EXCEPT ALL TABLE expected) AS extra
    UNION ALL
    SELECT * FROM (TABLE expected EXCEPT ALL TABLE actual) AS missing
    """
    differences = connection.execute(query).fetchall()
    require(not differences, f"Synthetic reporting cases differ from expectations: {differences}")
    zero = connection.execute("""
        SELECT count(*) FILTER (WHERE late)::numeric / nullif(count(*) FILTER (WHERE eligible), 0)
               AS rate
        FROM (VALUES (NULL::boolean, false)) AS synthetic(late, eligible)
    """).fetchone()
    require(zero["rate"] is None, "Synthetic zero-eligibility rate should be NULL")

def examples(connection, profile):
    with connection.cursor() as cursor:
        cursor.execute(EXAMPLES, prepare=False)
        cohorts = cursor.fetchall()
        require(cursor.nextset(), "Late-rate example did not execute")
        rate = cursor.fetchone()
        require(cursor.nextset(), "Quality example did not execute")
        quality = cursor.fetchone()
    delivery, missing = profile["delivery"], profile["orders"]["missing"]
    expected_quality = {key: delivery[key] for key in (
        "delivered_without_actual", "actual_with_other_status", "actual_before_purchase",
        "actual_before_carrier", "carrier_before_approval",
    ) if key in delivery}
    expected_quality.update({
        "orders_without_items": profile["join"]["orders_without_items"],
        "missing_approval": missing["order_approved_at"],
        "missing_carrier": missing["order_delivered_carrier_date"],
        "missing_actual": missing["order_delivered_customer_date"],
        "missing_estimate": missing["order_estimated_delivery_date"],
        "delivered_without_actual": delivery["delivered_status_without_actual"],
        "estimate_before_purchase": delivery["estimate_calendar_date_before_purchase"],
    })
    require(quality == expected_quality, f"Reporting quality differs from the source profile: {quality}")
    require(rate["eligible_orders"] == delivery["orders_with_actual_and_estimate"]
            and rate["late_orders"] == delivery["actual_calendar_date_after_estimate"],
            f"Late rate population differs from the source profile: {rate}")
    require(sum(r["orders"] for r in cohorts) == profile["orders"]["rows"], "Cohort total differs")
    return cohorts, rate, quality

def view_details(connection):
    return connection.execute("""
        SELECT c.relkind, pg_get_userbyid(c.relowner) AS owner
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'reporting' AND c.relname = 'order_summary'
    """).fetchone()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-only", action="store_true")
    mode = parser.parse_args()
    profile = json.loads((ROOT / "profile.json").read_text())
    password = password_prompt()
    require(password, "Password entry was cancelled")
    before_test = rollback_snapshot(password)

    with connect("retail_orders", password) as connection, connection.transaction():
        isolation = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
        connection.execute(isolation + (" READ ONLY" if mode.verify_only else ""))
        reader(connection)
        identity = connection.execute("""
            SELECT current_database() AS database, current_user AS verification_role,
                   current_setting('server_version') AS server_version,
                   inet_server_addr()::text AS host, inet_server_port() AS port
        """).fetchone()
        require(identity["database"] == "retail_orders" and identity["port"] == 5432,
                f"Unexpected database or port: {identity}")
        existing = view_details(connection)
        before = snapshot(connection, "staging")
        manifest = connection.execute("""
            SELECT orders_sha256, items_sha256, status, orders_count, items_count
            FROM staging.load_manifest
        """).fetchall()
        orders, items = profile["orders"], profile["order_items"]
        require(manifest == [{
            "orders_sha256": orders["csv_sha256"], "items_sha256": items["csv_sha256"],
            "status": "completed", "orders_count": orders["rows"], "items_count": items["rows"],
        }], "Staging manifest differs from profile.json")
        require(before["orders"]["rows"] == orders["rows"] and before["order_items"]["rows"] == items["rows"],
                "Staging row counts differ from profile.json")
        if mode.verify_only:
            require(existing and existing["relkind"] == "v", "Expected reporting.order_summary view")
        else:
            require(existing is None, f"reporting.order_summary already exists: {existing}. Left untouched.")
            connection.execute("RESET ROLE")
            connection.execute("CREATE SCHEMA IF NOT EXISTS reporting")
            connection.execute("CREATE VIEW reporting.order_summary AS " + MODEL)
            reader(connection)
        require(not connection.execute("""
            SELECT has_table_privilege('retail_loader', 'reporting.order_summary', 'SELECT')
                   OR has_table_privilege('retail_loader', 'reporting.order_summary', 'INSERT')
                   OR has_table_privilege('retail_loader', 'reporting.order_summary', 'UPDATE')
                   OR has_table_privilege('retail_loader', 'reporting.order_summary', 'DELETE')
                   AS broadened
        """).fetchone()["broadened"], "retail_loader has reporting view privileges")
        connection.execute(QUALITY)
        check_fixture(connection)
        cohorts, rate, quality = examples(connection, profile)
        totals = connection.execute("""
            SELECT count(*) AS orders, sum(item_count) AS items,
                   sum(item_value) AS item_value, sum(freight_value) AS freight_value
            FROM reporting.order_summary
        """).fetchone()
        sample = """
            SELECT order_id, order_status, item_count, distinct_seller_count, has_items,
                   item_value, freight_value, delivery_comparison_eligible, is_late_against_estimate
            FROM reporting.order_summary WHERE {condition} ORDER BY order_id LIMIT 1
        """
        samples = [connection.execute(sample.format(condition=condition)).fetchone()
                   for condition in ("item_count > 1", "NOT has_items")]
        require(all(samples), "Expected one multi-item sample and one no-item sample")
        require(snapshot(connection, "staging") == before, "Staging changed inside the build transaction")
        view = view_details(connection)

    with connect("retail_orders", password) as connection, connection.transaction():
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        reader(connection)
        require(view_details(connection) == view, "View is not visible after commit")
        require(connection.execute("SELECT count(*) AS n FROM reporting.order_summary").fetchone()["n"]
                == totals["orders"], "Reporting row count changed after commit")
        require(snapshot(connection, "staging") == before, "Staging or manifest changed after commit")
    require(rollback_snapshot(password) == before_test, "Rollback staging or retained test data changed")

    report = {
        "recorded_at": datetime.now().astimezone().isoformat(),
        "command": r".venv\Scripts\python.exe -B build_verify_reporting.py" + (" --verify-only" if mode.verify_only else ""),
        "identity": identity, "view": view, "mode": "verify" if mode.verify_only else "build",
        "totals": totals, "delivery_rate": rate, "quality": quality, "monthly_cohorts": cohorts,
        "local_sample_orders": samples, "synthetic_cases_passed": 6, "zero_denominator_null": True,
        "staging_and_manifest_unchanged": True, "reporting_access_granted_to_loader": False,
        "regular_staging": before, **before_test,
    }
    result = json.dumps(report, indent=2, default=str) + "\n"
    (ROOT / "reporting-verification.json").write_text(result, encoding="utf-8")
    print(result, end="")

if __name__ == "__main__":
    main()
