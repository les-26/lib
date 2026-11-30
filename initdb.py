#!/usr/bin/env python3
"""initdb - database setup for nanolib.  Kept apart from nanolib.py because it only runs at start-up.

    python initdb.py        create nanolib.db (or add any missing tables) and exit

The table layout lives in data/schema.sql.  Every statement there is IF NOT EXISTS, so running
this again never touches existing data.
"""
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

DATA_DIR = Path(__file__).with_name("data")       # schema.sql and style.css live here
SCHEMA_FILE = DATA_DIR / "schema.sql"
DEFAULT_DB = Path(__file__).with_name("nanolib.db")


def init_db(db_path=DEFAULT_DB):
    """Create the database file and any missing tables/indexes."""
    sql = SCHEMA_FILE.read_text(encoding="utf-8-sig")      # -sig: ignore a byte-order mark if present
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(sql)
    finally:
        conn.close()


def purge_old_loans(conn, days):
    """Delete returned loans older than `days` days (privacy: no long-term reading history)."""
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    with conn:
        conn.execute("DELETE FROM loans WHERE returned_date IS NOT NULL AND returned_date < ?",
                     (cutoff,))


if __name__ == "__main__":
    init_db()
    print("Database ready:", DEFAULT_DB)
    sys.exit(0)
