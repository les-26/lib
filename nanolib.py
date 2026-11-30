#!/usr/bin/env python3
"""nanolib - a tiny library system for one PC (Windows 10/11, Python 3, standard library only).

    python nanolib.py                  start the program and open the screen in the browser
    python nanolib.py --port 8765      same, choosing the port
    python nanolib.py --no-browser     start without opening the browser

Related programs in this folder:
    loadbooks.py   bulk-load books from a CSV file (python loadbooks.py --help)
    initdb.py      database setup; runs automatically at start-up

Data lives in nanolib.db next to this file.  Back that one file up regularly.
"""
import argparse
import html
import json
import re
import sqlite3
import sys
import threading
import traceback
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from string import Template

from initdb import DATA_DIR, DEFAULT_DB, init_db, purge_old_loans   # one-time setup lives in initdb.py

DB_PATH = DEFAULT_DB
CSS_FILE = DATA_DIR / "style.css"
TEMPLATE_DIR = DATA_DIR / "templates"      # the HTML for every screen
HOST = "127.0.0.1"         # this PC only - never reachable from the network
PORT = 8765
LOAN_DAYS = 21              # loan period (also the renewal length)
HISTORY_DAYS = 30           # returned loans are deleted this many days after return
USER_AGENT = "nanolib-library-system"
LOOKUP_URL = "https://openlibrary.org/api/books?bibkeys=ISBN:%s&format=json&jscmd=data"


# --------------------------------------------------------------------------- database

def connect():
    """Open the database (it must already exist - see startup())."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def startup():
    """Run once when the program starts: create the database if needed, drop old loan history."""
    init_db(DB_PATH)
    conn = connect()
    try:
        purge_old_loans(conn, HISTORY_DAYS)
    finally:
        conn.close()


def one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


def many(conn, sql, *args):
    return conn.execute(sql, args).fetchall()


def parse_number(text):
    """Digits only, at most 18 of them -> int, otherwise None."""
    text = (text or "").strip()
    if text.isdigit() and len(text) <= 18:
        return int(text)
    return None


def clean_isbn(text):
    """Strip dashes/spaces; return a 10- or 13-character ISBN, or '' if it isn't one."""
    s = re.sub(r"[^0-9Xx]", "", text or "").upper()
    return s if len(s) in (10, 13) else ""


def isbn_ok(isbn):
    """True if the ISBN's check digit is right (catches typing mistakes and made-up numbers)."""
    if len(isbn) == 13 and isbn.isdigit():
        return sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(isbn)) % 10 == 0
    if len(isbn) == 10 and isbn[:9].isdigit() and (isbn[9].isdigit() or isbn[9] == "X"):
        total = sum((10 - i) * (10 if d == "X" else int(d)) for i, d in enumerate(isbn))
        return total % 11 == 0
    return False


def get_member(conn, member_id):
    return one(conn, "SELECT * FROM members WHERE member_id = ?", member_id)


def get_book(conn, item_id):
    return one(conn, "SELECT * FROM books WHERE item_id = ?", item_id)


def open_loan(conn, item_id):
    return one(conn, "SELECT l.*, m.name AS member_name FROM loans l "
                     "JOIN members m USING (member_id) "
                     "WHERE l.item_id = ? AND l.returned_date IS NULL", item_id)


def next_hold(conn, item_id):
    return one(conn, "SELECT h.*, m.name AS member_name, m.room AS member_room FROM holds h "
                     "JOIN members m USING (member_id) WHERE h.item_id = ? "
                     "ORDER BY h.placed_date, h.hold_id LIMIT 1", item_id)


def fmt_date(iso):
    try:
        return date.fromisoformat(iso).strftime("%b %d, %Y")
    except (TypeError, ValueError):
        return iso or ""


def book_label(book):
    return book["title"] or ("book %s" % book["item_id"])


def record_use(conn, item_id, kind):
    """Count one use of a copy ('out', 'renew' or 'hold') for the Demand report.  No member is stored."""
    conn.execute("INSERT INTO usage_log (item_id, event_date, kind) VALUES (?,?,?)",
                 (item_id, date.today().isoformat(), kind))


# --------------------------------------------------------------------------- library rules
# Each action returns (level, message); level is "ok", "warn" or "bad".

def check_out(conn, member_id, item_id):
    member = get_member(conn, member_id)
    if member is None:
        return "bad", "There is no member number %s." % member_id
    if not member["active"]:
        return "bad", "%s is not an active member." % member["name"]
    book = get_book(conn, item_id)
    if book is None:
        return "bad", "There is no book numbered %s." % item_id
    loan = open_loan(conn, item_id)
    if loan is not None:
        if loan["member_id"] == member_id:
            return "warn", "%s already has '%s' (due %s)." % (
                member["name"], book_label(book), fmt_date(loan["due_date"]))
        return "bad", "'%s' is checked out to %s (due %s)." % (
            book_label(book), loan["member_name"], fmt_date(loan["due_date"]))
    hold = next_hold(conn, item_id)
    if hold is not None and hold["member_id"] != member_id:
        return "bad", "'%s' is on hold for %s (member %s). It cannot go to anyone else." % (
            book_label(book), hold["member_name"], hold["member_id"])
    today = date.today()
    due = today + timedelta(days=LOAN_DAYS)
    with conn:
        conn.execute("INSERT INTO loans (item_id, member_id, out_date, due_date) VALUES (?,?,?,?)",
                     (item_id, member_id, today.isoformat(), due.isoformat()))
        conn.execute("DELETE FROM holds WHERE item_id = ? AND member_id = ?", (item_id, member_id))
        record_use(conn, item_id, "out")
    return "ok", "Checked out '%s' to %s. Due %s." % (
        book_label(book), member["name"], fmt_date(due.isoformat()))


def check_in(conn, item_id):
    book = get_book(conn, item_id)
    if book is None:
        return "bad", "There is no book numbered %s." % item_id
    loan = open_loan(conn, item_id)
    if loan is None:
        return "warn", "'%s' was not checked out." % book_label(book)
    with conn:
        conn.execute("UPDATE loans SET returned_date = ? WHERE loan_id = ?",
                     (date.today().isoformat(), loan["loan_id"]))
        hold = next_hold(conn, item_id)
        if hold is not None:
            conn.execute("UPDATE holds SET status = 'ready' WHERE hold_id = ?", (hold["hold_id"],))
    text = "Returned '%s' (was with %s)." % (book_label(book), loan["member_name"])
    if hold is not None:
        return "warn", "%s  SET THIS BOOK ASIDE: it is on hold for %s (member %s%s)." % (
            text, hold["member_name"], hold["member_id"],
            ", room " + hold["member_room"] if hold["member_room"] else "")
    return "ok", text


def renew(conn, loan_id):
    loan = one(conn, "SELECT * FROM loans WHERE loan_id = ? AND returned_date IS NULL", loan_id)
    if loan is None:
        return "bad", "That loan is no longer open."
    if next_hold(conn, loan["item_id"]) is not None:
        return "bad", "Cannot renew: someone has this book on hold."
    due = date.today() + timedelta(days=LOAN_DAYS)
    with conn:
        conn.execute("UPDATE loans SET due_date = ? WHERE loan_id = ?", (due.isoformat(), loan_id))
        record_use(conn, loan["item_id"], "renew")
    return "ok", "Renewed. New due date %s." % fmt_date(due.isoformat())


def place_hold(conn, member_id, item_id):
    member = get_member(conn, member_id)
    if member is None or not member["active"]:
        return "bad", "There is no active member number %s." % member_id
    book = get_book(conn, item_id)
    if book is None:
        return "bad", "There is no book numbered %s." % item_id
    loan = open_loan(conn, item_id)
    holds = many(conn, "SELECT * FROM holds WHERE item_id = ?", item_id)
    if loan is None and not holds:
        return "warn", "'%s' is on the shelf - just check it out." % book_label(book)
    if loan is not None and loan["member_id"] == member_id:
        return "warn", "%s already has this book." % member["name"]
    if any(h["member_id"] == member_id for h in holds):
        return "warn", "%s already has a hold on this book." % member["name"]
    with conn:
        conn.execute("INSERT INTO holds (item_id, member_id, placed_date) VALUES (?,?,?)",
                     (item_id, member_id, date.today().isoformat()))
        record_use(conn, item_id, "hold")
    return "ok", "Hold placed on '%s' for %s." % (book_label(book), member["name"])


def cancel_hold(conn, hold_id):
    hold = one(conn, "SELECT * FROM holds WHERE hold_id = ?", hold_id)
    if hold is None:
        return "warn", "That hold was already removed."
    with conn:
        conn.execute("DELETE FROM holds WHERE hold_id = ?", (hold_id,))
        # the book may be sitting on the hold shelf: pass it to the next person in line
        nxt = next_hold(conn, hold["item_id"])
        if nxt is not None and open_loan(conn, hold["item_id"]) is None and hold["status"] == "ready":
            conn.execute("UPDATE holds SET status = 'ready' WHERE hold_id = ?", (nxt["hold_id"],))
            return "warn", "Hold removed. The book on the hold shelf now goes to %s (member %s)." % (
                nxt["member_name"], nxt["member_id"])
    return "ok", "Hold removed."


def find_members(conn, text):
    text = (text or "").strip()
    if not text:
        return []
    number = parse_number(text)
    if number is not None:
        m = get_member(conn, number)
        if m is not None:
            return [m]
    return many(conn, "SELECT * FROM members WHERE instr(lower(name), lower(?)) > 0 "
                      "ORDER BY name LIMIT 25", text)


def find_books(conn, text):
    text = (text or "").strip()
    if not text:
        return []
    number = parse_number(text)
    if number is not None:
        b = get_book(conn, number)
        if b is not None:
            return [b]
    isbn = clean_isbn(text)
    if isbn:
        found = many(conn, "SELECT * FROM books WHERE isbn = ? ORDER BY item_id", isbn)
        if found:
            return found
    return many(conn, "SELECT * FROM books WHERE instr(lower(title), lower(?)) > 0 "
                      "OR instr(lower(author), lower(?)) > 0 ORDER BY title LIMIT 50", text, text)


def overdue_loans(conn):
    return many(conn, "SELECT l.*, m.name, m.room, m.phone, b.title FROM loans l "
                      "JOIN members m USING (member_id) JOIN books b USING (item_id) "
                      "WHERE l.returned_date IS NULL AND l.due_date < ? ORDER BY l.due_date",
                date.today().isoformat())


# --------------------------------------------------------------------------- Open Library

def parse_books_api(data, isbn):
    """Pull the fields we keep out of an Open Library Books API response, or None.

    A record with no title is treated as 'not found', and so is one whose own ISBN list
    doesn't contain the ISBN asked for.  Open Library is edited by the public, so even a
    matching record can be wrong - spot-check imported titles.
    """
    rec = data.get("ISBN:" + isbn) if isinstance(data, dict) else None
    if not isinstance(rec, dict):
        return None
    title = (rec.get("title") or "").strip()
    if not title:
        return None
    ids = rec.get("identifiers") or {}
    known = set(ids.get("isbn_13") or []) | set(ids.get("isbn_10") or [])
    if known and isbn not in known:
        return None
    subtitle = (rec.get("subtitle") or "").strip()
    names = lambda key: ", ".join(x.get("name", "") for x in rec.get(key) or [] if x.get("name"))
    return {
        "title": title + (": " + subtitle if subtitle else ""),
        "author": names("authors"),
        "publisher": names("publishers"),
        "published": (rec.get("publish_date") or "").strip(),
    }


def lookup_isbn(isbn):
    """Ask Open Library about an ISBN.  Returns a dict, or None if not found / no internet."""
    isbn = clean_isbn(isbn)
    if not isbn_ok(isbn):                    # also rejects '' - never ask about a mistyped number
        return None
    req = urllib.request.Request(LOOKUP_URL % isbn, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return parse_books_api(json.load(resp), isbn)
    except (OSError, ValueError):
        return None


def save_book(conn, item_id, isbn, title, author, publisher, published, notes):
    with conn:
        conn.execute(
            "INSERT INTO books (item_id, isbn, title, author, publisher, published, notes) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET isbn=excluded.isbn, "
            "title=excluded.title, author=excluded.author, publisher=excluded.publisher, "
            "published=excluded.published, notes=excluded.notes",
            (item_id, isbn, title, author, publisher, published, notes))


# --------------------------------------------------------------------------- HTML templates
# All markup lives in data/templates/*.html.  A template holds $placeholders; render() fills them
# in and HTML-escapes every value, except Markup (the output of another render()).  A file may
# hold extra pieces after lines like "<!--# row -->", used as render("file#row").

class Markup(str):
    """Text that is already safe HTML (it came out of a template): never escaped a second time."""

    def __add__(self, other):
        return Markup(str.__add__(self, esc(other)))

    def __radd__(self, other):
        return Markup(esc(other) + str(self))


def esc(value):
    if isinstance(value, Markup):
        return str(value)
    return html.escape("" if value is None else str(value))


_templates = {}                  # path -> (file modified time, {piece name: template text})


def _load(name):
    filename, _, piece = name.partition("#")
    path = TEMPLATE_DIR / (filename + ".html")
    stamp = path.stat().st_mtime_ns
    cached = _templates.get(path)
    if cached is None or cached[0] != stamp:             # re-read when the file is edited
        text = path.read_text(encoding="utf-8-sig")      # -sig: ignore a byte-order mark Notepad may add
        parts = re.split(r"^<!--# (\w+) -->\n", text, flags=re.M)
        pieces = dict(zip(parts[1::2], parts[2::2]))
        pieces[""] = parts[0]
        cached = _templates[path] = (stamp, pieces)
    return cached[1][piece]


def render(template, /, **values):
    """Fill a template.  Every placeholder must be given a value (a missing one is an error).
    (`template` is positional-only so that templates can have a $template or $name placeholder.)"""
    return Markup(Template(_load(template)).substitute({k: esc(v) for k, v in values.items()}))


def join(items):
    """Glue rendered pieces together (plain text items are escaped)."""
    return Markup("".join(esc(item) for item in items))


def page(title, body):
    return render("layout", title=title, body=body)


def msg(level, text):
    return render("msg", level=level, text=text)


def flash_url(base, level, text, **extra):
    q = dict(extra, lvl=level, note=text)
    return base + "?" + urllib.parse.urlencode(q)


def flash(p):
    if not p.get("note"):
        return Markup("")
    return msg(p["lvl"] if p.get("lvl") in ("ok", "warn", "bad") else "ok", p["note"])


def member_line(m):
    bits = ["member %s" % m["member_id"]]
    if m["room"]:
        bits.append("room " + m["room"])
    if not m["active"]:
        bits.append("INACTIVE")
    return "%s (%s)" % (m["name"], ", ".join(bits))


def worldcat_url(isbn):
    return "https://search.worldcat.org/search?q=bn%3A" + urllib.parse.quote(isbn)


def pick_member(conn, text, target):
    """Return (member, html).  member is set only when exactly one person matches."""
    form = render("member_picker", target=target, text=text)
    if not text:
        return None, form
    found = find_members(conn, text)
    if not found:
        return None, msg("bad", "No member found for '%s'." % text) + form
    if len(found) == 1:
        return found[0], Markup("")
    items = join(render("member_picker#match_item", target=target, member_id=m["member_id"],
                        label=member_line(m)) for m in found)
    return None, form + render("member_picker#matches", items=items)


# --------------------------------------------------------------------------- demand report

DEMAND_PERIODS = ((90, "3 months"), (180, "6 months"), (365, "12 months"), (730, "2 years"))


def tracking_since(conn):
    row = one(conn, "SELECT value FROM meta WHERE key = 'tracking_since'")
    return row["value"] if row else date.today().isoformat()


def demand_report(conn, days=365, most_first=False, limit=100):
    """One row per book: borrows/renewals/holds in the last `days` days plus the last time it went out.
    Default order is the LEAST borrowed first (the candidates to move out when shelves are full)."""
    since = (date.today() - timedelta(days=days)).isoformat()
    direction = "DESC" if most_first else "ASC"
    return many(conn,
                "SELECT b.item_id, b.title, b.author, "
                " COALESCE(SUM(u.kind = 'out'   AND u.event_date >= ?), 0) AS outs, "
                " COALESCE(SUM(u.kind = 'renew' AND u.event_date >= ?), 0) AS renews, "
                " COALESCE(SUM(u.kind = 'hold'  AND u.event_date >= ?), 0) AS holds, "
                " MAX(CASE WHEN u.kind = 'out' THEN u.event_date END) AS last_out "
                "FROM books b LEFT JOIN usage_log u USING (item_id) GROUP BY b.item_id "
                "ORDER BY outs %s, holds %s, last_out %s, b.item_id LIMIT ?" % (direction, direction, direction),
                since, since, since, limit)


def book_demand(conn, item_id, days=365):
    """(times borrowed in the last `days` days, date of the last borrow or None) for one copy."""
    since = (date.today() - timedelta(days=days)).isoformat()
    row = one(conn, "SELECT COALESCE(SUM(event_date >= ?), 0) AS n, MAX(event_date) AS last "
                    "FROM usage_log WHERE item_id = ? AND kind = 'out'", since, item_id)
    return row["n"], row["last"]


# --------------------------------------------------------------------------- pages

def h_home(conn, p, post):
    body = render("home", flash=flash(p),
                  late=len(overdue_loans(conn)),
                  books=one(conn, "SELECT COUNT(*) n FROM books")["n"],
                  members=one(conn, "SELECT COUNT(*) n FROM members WHERE active = 1")["n"],
                  out=one(conn, "SELECT COUNT(*) n FROM loans WHERE returned_date IS NULL")["n"])
    return page("Library", body)


def h_checkout(conn, p, post):
    member, picker = pick_member(conn, p.get("member", p.get("m", "")).strip(), "/checkout")
    if member is None:
        return page("Check out", picker)
    result = Markup("")
    if post and p.get("item", "").strip():
        item = parse_number(p["item"])
        level, text = (check_out(conn, member["member_id"], item) if item is not None
                       else ("bad", "'%s' is not a book number." % p["item"].strip()))
        result = msg(level, text)
    loans = many(conn, "SELECT l.due_date, b.title, b.item_id FROM loans l JOIN books b USING (item_id) "
                       "WHERE l.member_id = ? AND l.returned_date IS NULL ORDER BY l.due_date",
                 member["member_id"])
    have = join(render("checkout#loan_item", title=r["title"] or r["item_id"],
                       due=fmt_date(r["due_date"])) for r in loans) or render("checkout#no_loans")
    return page("Check out", render("checkout", who=member_line(member), result=result,
                                    member_id=member["member_id"], name=member["name"], loans=have))


def h_checkin(conn, p, post):
    result = Markup("")
    if post and p.get("item", "").strip():
        item = parse_number(p["item"])
        level, text = (check_in(conn, item) if item is not None
                       else ("bad", "'%s' is not a book number." % p["item"].strip()))
        result = msg(level, text)
    return page("Check in", render("checkin", result=result))


def h_member(conn, p, post):
    member, picker = pick_member(conn, p.get("m", "").strip(), "/member")
    if member is None:
        return page("Find a member", flash(p) + picker)
    mid = member["member_id"]
    loans = many(conn, "SELECT l.*, b.title FROM loans l JOIN books b USING (item_id) "
                       "WHERE l.member_id = ? AND l.returned_date IS NULL ORDER BY l.due_date", mid)
    holds = many(conn, "SELECT h.*, b.title FROM holds h JOIN books b USING (item_id) "
                       "WHERE h.member_id = ? ORDER BY h.placed_date", mid)
    today = date.today().isoformat()
    loan_rows = join(render("member#loan_row", item_id=r["item_id"], title=r["title"] or r["item_id"],
                            due=fmt_date(r["due_date"]), loan_id=r["loan_id"], member_id=mid,
                            overdue=render("member#overdue_flag") if r["due_date"] < today else "")
                     for r in loans)
    hold_rows = join(render("member#hold_row", item_id=r["item_id"], title=r["title"] or r["item_id"],
                            placed=fmt_date(r["placed_date"]), hold_id=r["hold_id"], member_id=mid,
                            status="READY - on the hold shelf" if r["status"] == "ready" else "waiting")
                     for r in holds)
    body = render("member", flash=flash(p), who=member_line(member), phone=member["phone"] or "-",
                  member_id=mid, loan_count=len(loans), hold_count=len(holds),
                  loans=render("member#loans_table", rows=loan_rows) if loans else render("member#none"),
                  holds=render("member#holds_table", rows=hold_rows) if holds else render("member#none"))
    return page("Member: " + member["name"], body)


def h_book(conn, p, post):
    text = p.get("b", "").strip()
    form = render("book_find", text=text)
    if not text:
        return page("Find a book", flash(p) + form)
    found = find_books(conn, text)
    if not found:
        return page("Find a book", msg("bad", "No book found for '%s'." % text) + form)
    if len(found) > 1:
        items = join(render("book_find#match_item", item_id=b["item_id"],
                            title=b["title"] or "(no title)", author=b["author"]) for b in found)
        return page("Find a book", form + render("book_find#matches", items=items))
    book = found[0]
    iid = book["item_id"]
    loan = open_loan(conn, iid)
    holds = many(conn, "SELECT h.*, m.name FROM holds h JOIN members m USING (member_id) "
                       "WHERE h.item_id = ? ORDER BY h.placed_date, h.hold_id", iid)
    if loan is not None:
        late = loan["due_date"] < date.today().isoformat()
        status = msg("bad" if late else "warn", "Checked out to %s (member %s). Due %s.%s" % (
            loan["member_name"], loan["member_id"], fmt_date(loan["due_date"]),
            " OVERDUE." if late else ""))
    elif holds and holds[0]["status"] == "ready":
        status = msg("warn", "On the hold shelf for %s (member %s)." % (holds[0]["name"],
                                                                      holds[0]["member_id"]))
    else:
        status = msg("ok", "On the shelf.")
    hold_list = join(render("book#hold_item", name=h["name"], member_id=h["member_id"],
                            placed=fmt_date(h["placed_date"]),
                            ready=" - READY" if h["status"] == "ready" else "")
                     for h in holds) or render("book#no_holds")
    isbn = book["isbn"]
    times, last = book_demand(conn, iid)
    demand_text = "%s time%s%s" % (times, "" if times == 1 else "s",
                                   " (last: %s)" % fmt_date(last) if last else "")
    details = join(render("book#detail_row", label=k, value=v) for k, v in (
        ("Author", book["author"]), ("Publisher", book["publisher"]),
        ("Published", book["published"]), ("ISBN", isbn), ("Book number", iid),
        ("Borrowed, last 12 months", demand_text), ("Notes", book["notes"])) if v)
    body = render("book", flash=flash(p), status=status, details=details, holds=hold_list,
                  item_id=iid, worldcat=render("book#worldcat", url=worldcat_url(isbn)) if isbn else "")
    return page(book["title"] or "Book %s" % iid, body)


def h_overdue(conn, p, post):
    rows = overdue_loans(conn)
    if not rows:
        return page("Overdue books", msg("ok", "Nothing is overdue."))
    today = date.today()
    items = join(render("overdue#row", member_id=r["member_id"], name=r["name"], room=r["room"] or "-",
                        phone=r["phone"] or "-", item_id=r["item_id"], title=r["title"] or r["item_id"],
                        due=fmt_date(r["due_date"]),
                        days=(today - date.fromisoformat(r["due_date"])).days) for r in rows)
    return page("Overdue books", render("overdue", rows=items))


def h_demand(conn, p, post):
    days = parse_number(p.get("days", "")) or 365
    days = days if days in dict(DEMAND_PERIODS) else 365
    most_first = p.get("order") == "high"
    limit = min(parse_number(p.get("limit", "")) or 100, 1000)
    rows = demand_report(conn, days, most_first, limit)
    items = join(render("demand#row", item_id=r["item_id"], title=r["title"] or r["item_id"],
                        author=r["author"], outs=r["outs"], renews=r["renews"], holds=r["holds"],
                        last=fmt_date(r["last_out"]) if r["last_out"] else "not yet") for r in rows)
    body = render("demand", rows=items, days=days, order="high" if most_first else "low",
                  period=dict(DEMAND_PERIODS)[days],
                  sort="MOST borrowed first" if most_first else "LEAST borrowed first",
                  since=fmt_date(tracking_since(conn)), shown=len(rows))
    return page("Demand report", body)


def h_addbook(conn, p, post):
    keys = ("item_id", "isbn", "title", "author", "publisher", "published", "notes")
    values = {k: p.get(k, "").strip() for k in keys}
    note = flash(p)
    if not post and p.get("b"):                              # editing an existing book
        existing = get_book(conn, parse_number(p["b"]) or -1)
        if existing is not None:
            values = {k: str(existing[k]) for k in keys}
    if post:
        item_id = parse_number(values["item_id"])
        if item_id is None:
            note = msg("bad", "The book number must be digits only.")
        else:
            if p.get("action") == "lookup":
                found = lookup_isbn(values["isbn"])
                if found:
                    for k, v in found.items():
                        values[k] = values[k] or v
                    note = msg("ok", "Found it. Check the details, then press Save.")
                elif not isbn_ok(clean_isbn(values["isbn"])):
                    note = msg("warn", "That is not a valid ISBN - please check the digits.")
                else:
                    note = msg("warn", "Not found (or no internet). Type the details by hand.")
            else:
                values["isbn"] = clean_isbn(values["isbn"]) or values["isbn"]
                save_book(conn, item_id, values["isbn"], values["title"], values["author"],
                          values["publisher"], values["published"], values["notes"])
                return Redirect(flash_url("/book", "ok", "Saved.", b=item_id))
    labels = (("item_id", "Book number (from the sticker)"), ("isbn", "ISBN"), ("title", "Title"),
              ("author", "Author"), ("publisher", "Publisher"), ("published", "Published"),
              ("notes", "Notes"))
    fields = join(render("addbook#field", label=lab, name=k, value=values[k],
                         autofocus=" autofocus" if k == "item_id" and not values[k] else "")
                  for k, lab in labels)
    return page("Add or edit a book", render("addbook", note=note, fields=fields))


def h_addmember(conn, p, post):
    values = {k: p.get(k, "").strip() for k in ("member_id", "name", "room", "phone")}
    active = p.get("active", "1" if not post else "") == "1"
    note = ""
    if not post and p.get("m"):
        existing = get_member(conn, parse_number(p["m"]) or -1)
        if existing is not None:
            values = {k: str(existing[k]) for k in values}
            active = bool(existing["active"])
    if post:
        number = parse_number(values["member_id"]) if values["member_id"] else None
        if not values["name"]:
            note = msg("bad", "Please type the member's name.")
        elif values["member_id"] and number is None:
            note = msg("bad", "The member number must be digits only.")
        else:
            with conn:
                if number is None:                           # let the database pick the next number
                    cur = conn.execute("INSERT INTO members (name, room, phone, active) VALUES (?,?,?,?)",
                                       (values["name"], values["room"], values["phone"], int(active)))
                    number = cur.lastrowid
                else:
                    conn.execute(
                        "INSERT INTO members (member_id, name, room, phone, active) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(member_id) DO UPDATE SET name=excluded.name, room=excluded.room, "
                        "phone=excluded.phone, active=excluded.active",
                        (number, values["name"], values["room"], values["phone"], int(active)))
            return Redirect(flash_url("/member", "ok", "Saved. Member number is %d." % number, m=number))
    body = render("addmember", note=note, member_id=values["member_id"], name=values["name"],
                  room=values["room"], phone=values["phone"],
                  name_focus="" if values["name"] else " autofocus",
                  checked=" checked" if active else "")
    return page("Add or edit a member", body)


def h_renew(conn, p, post):
    level, text = (renew(conn, parse_number(p.get("loan_id")) or -1) if post else ("bad", "Use the button."))
    return Redirect(flash_url("/member", level, text, m=p.get("m", "")))


def h_cancelhold(conn, p, post):
    level, text = (cancel_hold(conn, parse_number(p.get("hold_id")) or -1) if post
                   else ("bad", "Use the button."))
    return Redirect(flash_url("/member", level, text, m=p.get("m", "")))


def h_hold(conn, p, post):
    item = parse_number(p.get("item"))
    member = parse_number(p.get("member"))
    if not post or item is None:
        return Redirect("/book")
    if member is None:
        level, text = "bad", "Please type the member's number (digits only)."
    else:
        level, text = place_hold(conn, member, item)
    return Redirect(flash_url("/book", level, text, b=item))


class Redirect(str):
    """Returned by a page handler to send the browser somewhere else."""


class Stop(str):
    """Returned by a page handler: send this page, then shut the program down."""


def h_quit(conn, p, post):
    if post:
        return Stop(page("Stopped", render("quit#stopped")))
    return page("Quit the library?", render("quit"))


ROUTES = {"/": h_home, "/checkout": h_checkout, "/checkin": h_checkin, "/member": h_member,
          "/book": h_book, "/overdue": h_overdue, "/demand": h_demand, "/addbook": h_addbook,
          "/addmember": h_addmember, "/renew": h_renew, "/cancelhold": h_cancelhold,
          "/hold": h_hold, "/quit": h_quit}


# --------------------------------------------------------------------------- web server

class Handler(BaseHTTPRequestHandler):
    server_version = "nanolib"
    timeout = 30                                             # drop a connection that sits idle

    def log_message(self, fmt, *args):
        pass                                                 # keep the console quiet

    def _send(self, status, body="", location=None, content_type="text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self):
        """Refuse requests that aren't addressed to this PC (blocks DNS-rebinding tricks) and
        form posts coming from some other website."""
        port = self.server.server_port
        if self.headers.get("Host", "") not in ("127.0.0.1:%d" % port, "localhost:%d" % port):
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port)

    def _handle(self, post):
        if not self._allowed():
            return self._send(403, page("Not allowed", msg("bad", "Not allowed.")))
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/style.css" and not post:            # the one static file we serve
            try:
                css = CSS_FILE.read_text(encoding="utf-8-sig")   # re-read each time: edits show on refresh
            except OSError:
                return self._send(404, "/* style.css is missing from the data folder */",
                                  content_type="text/css; charset=utf-8")
            return self._send(200, css, content_type="text/css; charset=utf-8")
        params = {k: v[0] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=True).items()}
        if post:
            length = min(int(self.headers.get("Content-Length") or 0), 1_000_000)
            body = self.rfile.read(length).decode("utf-8", "replace")
            params.update({k: v[0] for k, v in
                           urllib.parse.parse_qs(body, keep_blank_values=True).items()})
        route = ROUTES.get(url.path)
        if route is None:
            return self._send(404, page("Not found", msg("bad", "There is no such page.")))
        conn = connect()
        try:
            result = route(conn, params, post)
        except Exception:
            traceback.print_exc()
            return self._send(500, page("Something went wrong",
                                        msg("bad", "Something went wrong. Nothing was lost - go back "
                                                   "and try again.")))
        finally:
            conn.close()
        if isinstance(result, Redirect):
            return self._send(303, "", location=str(result))
        self._send(200, result)
        if isinstance(result, Stop):                         # the page is sent; now stop serving
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    def do_GET(self):
        self._handle(False)

    def do_POST(self):
        self._handle(True)


class LibraryServer(ThreadingHTTPServer):
    # Threaded: browsers keep idle spare connections open, and a one-at-a-time server would sit
    # waiting on one of those while the real page request hangs.  Each request opens its own
    # database connection, so threads do not share one.
    # HTTPServer also turns on SO_REUSEADDR, which on Windows lets a SECOND copy bind a port that
    # is already in use.  Off, a second start-up fails cleanly and just opens the running one.
    allow_reuse_address = False


def serve(port=PORT, open_browser=True):
    url = "http://127.0.0.1:%d/" % port
    try:
        server = LibraryServer((HOST, port), Handler)
    except OSError:
        print("nanolib seems to be running already - opening it.")
        if open_browser:
            webbrowser.open(url)
        return
    startup()                                                # create the database on first run
    print("nanolib is running at %s  (close this window to stop it)" % url)
    if open_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="nanolib - tiny library system")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser")
    args = parser.parse_args(argv)
    serve(args.port, not args.no_browser)
    return 0


if __name__ == "__main__":
    sys.exit(main())
