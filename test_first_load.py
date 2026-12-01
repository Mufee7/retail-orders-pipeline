"""Verify the actual loader against a separate, pre-provisioned empty database."""
from contextlib import closing
import json

import psycopg

from load_staging import COUNTS, check_profile, check_rollback, load, prompt_password, read_snapshot, verify

DATABASE = "retail_orders_release_test"

def main():
    tables = read_snapshot()
    password = prompt_password()

    def connect():
        return closing(psycopg.connect(
            host="127.0.0.1", port=5432, dbname=DATABASE, user="retail_loader",
            password=password, autocommit=True, connect_timeout=5,
        ))

    with connect() as writer:
        if writer.execute("SELECT current_database(), current_user").fetchone() != (DATABASE, "retail_loader"):
            raise RuntimeError("Unexpected test database or role")
        if writer.execute(COUNTS).fetchone() != (0, 0, 0):
            raise RuntimeError("Test staging is not empty; existing rows were left untouched")
        rollback = check_rollback(writer, tables)
        first = load(writer, tables)
        if first != "loaded":
            raise RuntimeError("Expected a committed first load")
        with connect() as reader:
            committed = verify(reader)
            check_profile(committed, tables)
            repeat = load(writer, tables)
            if repeat != "already loaded (no-op)" or verify(reader) != committed:
                raise RuntimeError("Repeat changed the committed snapshot")
    print(json.dumps({"database": DATABASE, "rollback_counts": rollback,
                      "first": first, "repeat": repeat, "committed": committed}, indent=2))

if __name__ == "__main__":
    main()
