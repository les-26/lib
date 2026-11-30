#!/usr/bin/env python3
"""loadbooks - bulk-load books into the nanolib database from a CSV file.

    python loadbooks.py books.csv                  load the books exactly as written in the file
    python loadbooks.py books.csv --lookup         also fill in missing titles/authors from Open Library
    python loadbooks.py books.csv --overwrite      replace books that are already in the database

CSV needs a header row.  Columns: item_id, isbn, title, author, publisher, published, notes
(only item_id is required; extra columns are ignored).

Safe to run again: a book that is already in the database with a title is skipped, so nothing you
edited by hand is lost and an interrupted --lookup run simply picks up where it stopped.
Lookups pause one second between requests to be polite to Open Library (10,000 books is hours).
Run it with the library program closed or open - both are fine.
"""
import argparse
import csv
import sys
import time

import nanolib
from nanolib import clean_isbn, get_book, isbn_ok, lookup_isbn, parse_number, save_book

TEXT_FIELDS = ("title", "author", "publisher", "published")


def import_books(conn, csv_path, lookup=False, overwrite=False, pause=1.0, out=print):
    """Load books from a CSV file.  Returns (loaded, filled_from_lookup, skipped, problems)."""
    loaded = filled = skipped = 0
    problems = []
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        for line_no, row in enumerate(csv.DictReader(f), start=2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            item_id = parse_number(row.get("item_id"))
            if item_id is None:
                problems.append("line %d: bad item_id %r" % (line_no, row.get("item_id")))
                continue
            existing = get_book(conn, item_id)
            if existing is not None and existing["title"] and not overwrite:
                skipped += 1
                continue
            isbn = clean_isbn(row.get("isbn")) or row.get("isbn", "")
            fields = {k: row.get(k, "") for k in TEXT_FIELDS}
            if lookup and isbn and not fields["title"]:
                if isbn_ok(isbn):
                    time.sleep(pause)                  # be polite to Open Library
                    found = lookup_isbn(isbn)
                else:
                    found = None
                if found:
                    for k, v in found.items():
                        fields[k] = fields[k] or v
                    filled += 1
                else:
                    why = "not found" if isbn_ok(isbn) else "is not a valid ISBN"
                    problems.append("line %d: item %d ISBN %s %s - enter by hand"
                                    % (line_no, item_id, isbn, why))
            save_book(conn, item_id, isbn, fields["title"], fields["author"],
                      fields["publisher"], fields["published"], row.get("notes", ""))
            loaded += 1
            if loaded % 100 == 0:
                out("  ... %d books" % loaded)
    return loaded, filled, skipped, problems


def main(argv=None):
    parser = argparse.ArgumentParser(description="Bulk-load books into the nanolib database.")
    parser.add_argument("csvfile")
    parser.add_argument("--lookup", action="store_true",
                        help="fill missing titles/authors from Open Library (about 1 book per second)")
    parser.add_argument("--overwrite", action="store_true",
                        help="replace books already in the database (default: skip them)")
    args = parser.parse_args(argv)
    nanolib.startup()                                    # make sure the database and tables exist
    conn = nanolib.connect()
    try:
        loaded, filled, skipped, problems = import_books(
            conn, args.csvfile, lookup=args.lookup, overwrite=args.overwrite)
    except OSError as err:
        print("Cannot read %s: %s" % (args.csvfile, err))
        return 2
    finally:
        conn.close()
    print("Loaded %d books (%d filled from Open Library), skipped %d already in the database."
          % (loaded, filled, skipped))
    for line in problems:
        print("  PROBLEM:", line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
