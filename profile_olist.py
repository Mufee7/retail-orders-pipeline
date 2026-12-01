from collections import Counter
import csv
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
ORDERS = "olist_orders_dataset.csv"
ITEMS = "olist_order_items_dataset.csv"

def read_table(name, key, timestamps):
    archive = ROOT / "raw" / f"{name}.download"
    with ZipFile(archive) as bundle:
        if bundle.namelist() != [name]:
            raise ValueError(f"Unexpected archive members in {archive.name}: {bundle.namelist()}")
        payload = bundle.read(name)
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    columns = reader.fieldnames
    if columns is None or len(columns) != len(set(columns)) or not set(key + timestamps) <= set(columns):
        raise ValueError(f"Unexpected header in {name}: {columns}")
    rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError(f"Ragged CSV rows in {name}")

    counts = Counter(tuple(row[field] for field in key) for row in rows)
    timestamp_stats = {field: Counter(parsed=0, missing=0, invalid=0) for field in timestamps}
    for row in rows:
        for field in timestamps:
            raw = row[field]
            if not raw.strip():
                timestamp_stats[field]["missing"] += 1
                row[field] = None
                continue
            try:
                row[field] = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
                timestamp_stats[field]["parsed"] += 1
            except ValueError:
                timestamp_stats[field]["invalid"] += 1
                row[field] = None

    return rows, {
        "rows": len(rows),
        "columns": columns,
        "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "csv_sha256": hashlib.sha256(payload).hexdigest(),
        "missing": {
            field: timestamp_stats[field]["missing"] if field in timestamps
            else sum(not row[field].strip() for row in rows)
            for field in columns
        },
        "candidate_key": key,
        "null_key_rows": sum(n for values, n in counts.items() if any(not v.strip() for v in values)),
        "distinct_keys": len(counts),
        "duplicate_key_rows_beyond_first": sum(n - 1 for n in counts.values()),
        "timestamp_parsing": timestamp_stats,
    }

PURCHASE = "order_purchase_timestamp"
APPROVED = "order_approved_at"
CARRIER = "order_delivered_carrier_date"
ACTUAL = "order_delivered_customer_date"
ESTIMATE = "order_estimated_delivery_date"
orders, order_profile = read_table(ORDERS, ["order_id"], [PURCHASE, APPROVED, CARRIER, ACTUAL, ESTIMATE])
items, item_profile = read_table(ITEMS, ["order_id", "order_item_id"], ["shipping_limit_date"])
order_ids = {row["order_id"] for row in orders}
item_counts = Counter(row["order_id"] for row in items)
order_only = order_ids - item_counts.keys()
item_only = item_counts.keys() - order_ids
anomalies = Counter()
for order in orders:
    purchase, approved, carrier, actual, estimate = (order[field] for field in (PURCHASE, APPROVED, CARRIER, ACTUAL, ESTIMATE))
    delivered = order["order_status"] == "delivered"
    anomalies["delivered_status_without_actual"] += delivered and actual is None
    anomalies["actual_with_other_status"] += actual is not None and not delivered
    anomalies["actual_before_purchase"] += bool(actual and purchase and actual < purchase)
    anomalies["actual_before_carrier"] += bool(actual and carrier and actual < carrier)
    anomalies["carrier_before_approval"] += bool(carrier and approved and carrier < approved)
    anomalies["estimate_calendar_date_before_purchase"] += bool(estimate and purchase and estimate.date() < purchase.date())
    anomalies["actual_calendar_date_after_estimate"] += bool(actual and estimate and actual.date() > estimate.date())
    anomalies["orders_with_actual_and_estimate"] += bool(actual and estimate)
    anomalies["estimate_with_nonmidnight_time"] += bool(estimate and (estimate.hour or estimate.minute or estimate.second))

report = {
    "source": "https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce",
    "requested_version": 2,
    "orders": order_profile,
    "order_items": item_profile,
    "join": {
        "orders_with_items": len(order_ids & item_counts.keys()),
        "orders_without_items": len(order_only),
        "orders_without_items_by_status": Counter(r["order_status"] for r in orders if r["order_id"] in order_only),
        "item_order_ids_without_orders": len(item_only),
        "item_rows_without_orders": sum(item_counts[k] for k in item_only),
        "matched_orders_by_item_count": dict(sorted(Counter(item_counts[k] for k in order_ids & item_counts.keys()).items())),
    },
    "delivery": anomalies,
}
print(json.dumps(report, indent=2))
