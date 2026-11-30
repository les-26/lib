-- nanolib database layout.  Run by initdb.py when the program starts; safe to run again
-- (every statement is IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS books (
    item_id   INTEGER PRIMARY KEY,           -- the number on the sticker (one physical copy)
    isbn      TEXT NOT NULL DEFAULT '',
    title     TEXT NOT NULL DEFAULT '',
    author    TEXT NOT NULL DEFAULT '',
    publisher TEXT NOT NULL DEFAULT '',
    published TEXT NOT NULL DEFAULT '',
    notes     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS books_isbn ON books(isbn);
CREATE TABLE IF NOT EXISTS members (
    member_id INTEGER PRIMARY KEY,           -- the typed key / card number
    name      TEXT NOT NULL,
    room      TEXT NOT NULL DEFAULT '',
    phone     TEXT NOT NULL DEFAULT '',
    active    INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS loans (
    loan_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id       INTEGER NOT NULL REFERENCES books(item_id),
    member_id     INTEGER NOT NULL REFERENCES members(member_id),
    out_date      TEXT NOT NULL,
    due_date      TEXT NOT NULL,
    returned_date TEXT                        -- NULL = still out
);
-- a copy can only be out once at a time
CREATE UNIQUE INDEX IF NOT EXISTS one_open_loan ON loans(item_id) WHERE returned_date IS NULL;
-- Demand history: one row each time a copy is checked out, renewed or put on hold.  It has NO member
-- column on purpose, so it is not a reading history of any person and is safe to keep for years
-- (unlike `loans`, which initdb.purge_old_loans trims).  Used by the Demand report.
CREATE TABLE IF NOT EXISTS usage_log (
    item_id    INTEGER NOT NULL REFERENCES books(item_id),
    event_date TEXT NOT NULL,
    kind       TEXT NOT NULL                -- 'out', 'renew' or 'hold'
);
CREATE INDEX IF NOT EXISTS usage_item ON usage_log(item_id);
CREATE INDEX IF NOT EXISTS usage_date ON usage_log(event_date);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- when we started counting; "never borrowed" only means something after this date
INSERT OR IGNORE INTO meta (key, value) VALUES ('tracking_since', date('now', 'localtime'));
CREATE TABLE IF NOT EXISTS holds (
    hold_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     INTEGER NOT NULL REFERENCES books(item_id),
    member_id   INTEGER NOT NULL REFERENCES members(member_id),
    placed_date TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'waiting'   -- 'waiting' or 'ready' (set aside)
);
