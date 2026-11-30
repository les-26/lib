"""Tests for nanolib.  Run with the .venv active:   python -m unittest -v
They use a temporary database and need no internet."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
import socket
from pathlib import Path

import loadbooks
import nanolib

HERE = Path(__file__).parent


class DbTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_path = nanolib.DB_PATH
        nanolib.DB_PATH = Path(self.tmp.name) / "test.db"
        nanolib.init_db(nanolib.DB_PATH)                 # connect() no longer builds the tables
        self.conn = nanolib.connect()
        for mid, name in ((1, "Ann Adams"), (2, "Bob Brown"), (3, "Cy Clark")):
            self.conn.execute("INSERT INTO members (member_id, name, room) VALUES (?,?,?)",
                              (mid, name, "10%d" % mid))
        nanolib.save_book(self.conn, 555, "9780593241318", "Immune", "Philipp Dettmer", "", "", "")
        nanolib.save_book(self.conn, 556, "", "Other Book", "Someone", "", "", "")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        nanolib.DB_PATH = self.old_path
        self.tmp.cleanup()


class OpenLibraryParsing(unittest.TestCase):
    def test_real_sample(self):
        data = json.loads((HERE / "isbn_books_api.json").read_text(encoding="utf-8"))
        got = nanolib.parse_books_api(data, "9780593241318")
        self.assertEqual(got["title"],
                         "Immune: A Journey into the Mysterious System That Keeps You Alive")
        self.assertEqual(got["author"], "Philipp Dettmer")
        self.assertEqual(got["publisher"], "Random House")
        self.assertEqual(got["published"], "Sep 28, 2021")

    def test_record_without_title_is_not_found(self):
        junk = {"ISBN:9780000000000": {"publish_date": "2012", "identifiers": {}}}
        self.assertIsNone(nanolib.parse_books_api(junk, "9780000000000"))

    def test_record_for_a_different_isbn_is_rejected(self):
        wrong = {"ISBN:9781111111111": {"title": "Wrong", "identifiers": {"isbn_13": ["9782222222222"]}}}
        self.assertIsNone(nanolib.parse_books_api(wrong, "9781111111111"))

    def test_empty_response(self):
        self.assertIsNone(nanolib.parse_books_api({}, "9780593241318"))

    def test_isbn_check_digit(self):
        self.assertTrue(nanolib.isbn_ok("9780593241318"))        # Immune
        self.assertTrue(nanolib.isbn_ok("0593241312"))           # same book, ISBN-10
        self.assertTrue(nanolib.isbn_ok("080442957X"))           # ISBN-10 ending in X
        self.assertFalse(nanolib.isbn_ok("9780000000000"))       # made up (Open Library has it anyway)
        self.assertFalse(nanolib.isbn_ok("9780593241319"))       # one digit off
        self.assertFalse(nanolib.isbn_ok(""))

    def test_lookup_skips_network_for_bad_isbn(self):
        self.assertIsNone(nanolib.lookup_isbn("9780000000000"))

    def test_clean_isbn(self):
        self.assertEqual(nanolib.clean_isbn("978-0-593-24131-8"), "9780593241318")
        self.assertEqual(nanolib.clean_isbn("0-8044-2957-x"), "080442957X")
        self.assertEqual(nanolib.clean_isbn("12345"), "")


class Rules(DbTestCase):
    def test_check_out_and_in(self):
        level, text = nanolib.check_out(self.conn, 1, 555)
        self.assertEqual(level, "ok", text)
        due = nanolib.open_loan(self.conn, 555)["due_date"]
        self.assertEqual(due, (date.today() + timedelta(days=nanolib.LOAN_DAYS)).isoformat())
        self.assertEqual(nanolib.check_in(self.conn, 555)[0], "ok")
        self.assertIsNone(nanolib.open_loan(self.conn, 555))

    def test_cannot_check_out_twice(self):
        nanolib.check_out(self.conn, 1, 555)
        self.assertEqual(nanolib.check_out(self.conn, 2, 555)[0], "bad")
        self.assertEqual(nanolib.check_out(self.conn, 1, 555)[0], "warn")

    def test_unknown_member_and_book(self):
        self.assertEqual(nanolib.check_out(self.conn, 99, 555)[0], "bad")
        self.assertEqual(nanolib.check_out(self.conn, 1, 999)[0], "bad")
        self.assertEqual(nanolib.check_in(self.conn, 999)[0], "bad")

    def test_inactive_member(self):
        self.conn.execute("UPDATE members SET active = 0 WHERE member_id = 3")
        self.assertEqual(nanolib.check_out(self.conn, 3, 555)[0], "bad")

    def test_check_in_of_book_not_out(self):
        self.assertEqual(nanolib.check_in(self.conn, 555)[0], "warn")

    def test_hold_flow(self):
        nanolib.check_out(self.conn, 1, 555)
        self.assertEqual(nanolib.place_hold(self.conn, 2, 555)[0], "ok")
        self.assertEqual(nanolib.place_hold(self.conn, 2, 555)[0], "warn")      # duplicate
        self.assertEqual(nanolib.place_hold(self.conn, 1, 555)[0], "warn")      # already has it
        self.assertEqual(nanolib.renew(self.conn, nanolib.open_loan(self.conn, 555)["loan_id"])[0], "bad")
        level, text = nanolib.check_in(self.conn, 555)
        self.assertEqual(level, "warn")
        self.assertIn("Bob Brown", text)
        self.assertIn("SET THIS BOOK ASIDE", text)
        self.assertEqual(nanolib.check_out(self.conn, 3, 555)[0], "bad")        # not Cy's turn
        self.assertEqual(nanolib.check_out(self.conn, 2, 555)[0], "ok")         # Bob's turn
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM holds").fetchone()[0], 0)

    def test_hold_on_shelf_book_is_refused(self):
        self.assertEqual(nanolib.place_hold(self.conn, 2, 555)[0], "warn")

    def test_cancel_ready_hold_passes_book_to_next(self):
        nanolib.check_out(self.conn, 1, 555)
        nanolib.place_hold(self.conn, 2, 555)
        nanolib.place_hold(self.conn, 3, 555)
        nanolib.check_in(self.conn, 555)
        hold_id = nanolib.next_hold(self.conn, 555)["hold_id"]
        level, text = nanolib.cancel_hold(self.conn, hold_id)
        self.assertEqual(level, "warn")
        self.assertIn("Cy Clark", text)
        self.assertEqual(nanolib.next_hold(self.conn, 555)["status"], "ready")

    def test_renew(self):
        nanolib.check_out(self.conn, 1, 555)
        loan_id = nanolib.open_loan(self.conn, 555)["loan_id"]
        self.conn.execute("UPDATE loans SET due_date = '2020-01-01'")
        self.assertEqual(nanolib.renew(self.conn, loan_id)[0], "ok")
        self.assertGreater(nanolib.open_loan(self.conn, 555)["due_date"], date.today().isoformat())

    def test_overdue_list(self):
        nanolib.check_out(self.conn, 1, 555)
        self.assertEqual(len(nanolib.overdue_loans(self.conn)), 0)
        self.conn.execute("UPDATE loans SET due_date = '2020-01-01'")
        self.assertEqual([r["name"] for r in nanolib.overdue_loans(self.conn)], ["Ann Adams"])

    def test_old_returned_loans_are_purged(self):
        nanolib.check_out(self.conn, 1, 555)
        nanolib.check_in(self.conn, 555)
        old = (date.today() - timedelta(days=nanolib.HISTORY_DAYS + 1)).isoformat()
        self.conn.execute("UPDATE loans SET returned_date = ?", (old,))
        self.conn.commit()
        nanolib.startup()                                # the purge runs once at start-up
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0], 0)

    def test_search(self):
        self.assertEqual([m["name"] for m in nanolib.find_members(self.conn, "brown")], ["Bob Brown"])
        self.assertEqual(nanolib.find_members(self.conn, "2")[0]["name"], "Bob Brown")
        self.assertEqual(nanolib.find_books(self.conn, "555")[0]["title"], "Immune")
        self.assertEqual(nanolib.find_books(self.conn, "978-0-593-24131-8")[0]["item_id"], 555)
        self.assertEqual(nanolib.find_books(self.conn, "someone")[0]["item_id"], 556)
        self.assertEqual(nanolib.find_books(self.conn, "%"), [])                  # no wildcard surprises


class Demand(DbTestCase):
    def use(self, item, kind, when):
        self.conn.execute("INSERT INTO usage_log (item_id, event_date, kind) VALUES (?,?,?)",
                          (item, when, kind))
        self.conn.commit()

    def test_checkout_renew_and_hold_are_counted(self):
        nanolib.check_out(self.conn, 1, 555)
        nanolib.place_hold(self.conn, 2, 555)
        nanolib.renew(self.conn, nanolib.open_loan(self.conn, 555)["loan_id"])       # refused: on hold
        kinds = [r[0] for r in self.conn.execute("SELECT kind FROM usage_log ORDER BY rowid")]
        self.assertEqual(kinds, ["out", "hold"])
        nanolib.cancel_hold(self.conn, self.conn.execute("SELECT hold_id FROM holds").fetchone()[0])
        nanolib.renew(self.conn, nanolib.open_loan(self.conn, 555)["loan_id"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM usage_log WHERE kind='renew'").fetchone()[0], 1)

    def test_refused_actions_are_not_counted(self):
        nanolib.check_out(self.conn, 1, 555)
        nanolib.check_out(self.conn, 2, 555)                 # refused: already out
        nanolib.check_out(self.conn, 99, 556)                # refused: no such member
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM usage_log").fetchone()[0], 1)

    def test_history_has_no_member_and_survives_the_purge(self):
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(usage_log)")]
        self.assertNotIn("member_id", cols)
        nanolib.check_out(self.conn, 1, 555)
        nanolib.check_in(self.conn, 555)
        self.conn.execute("UPDATE loans SET returned_date = '2000-01-01'")
        self.conn.commit()
        nanolib.startup()                                    # purges the old loan...
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM loans").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM usage_log").fetchone()[0], 1)  # ...not this

    def test_report_orders_least_borrowed_first_and_honours_the_period(self):
        today = date.today()
        self.use(555, "out", (today - timedelta(days=10)).isoformat())
        self.use(555, "out", (today - timedelta(days=20)).isoformat())
        self.use(555, "out", (today - timedelta(days=400)).isoformat())   # outside 12 months
        self.use(556, "out", (today - timedelta(days=500)).isoformat())
        self.use(556, "hold", today.isoformat())
        rows = nanolib.demand_report(self.conn, 365)
        self.assertEqual([r["item_id"] for r in rows], [556, 555])            # 0 borrows before 2
        self.assertEqual((rows[0]["outs"], rows[0]["holds"]), (0, 1))
        self.assertEqual(rows[1]["outs"], 2)
        self.assertEqual(rows[1]["last_out"], (today - timedelta(days=10)).isoformat())
        most = nanolib.demand_report(self.conn, 365, most_first=True)
        self.assertEqual([r["item_id"] for r in most], [555, 556])
        self.assertEqual(nanolib.demand_report(self.conn, 730)[1]["outs"], 3)  # longer period counts more

    def test_never_borrowed_books_are_listed(self):
        rows = nanolib.demand_report(self.conn)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["outs"] == 0 and r["last_out"] is None for r in rows))

    def test_book_demand_line_and_tracking_date(self):
        self.assertEqual(nanolib.book_demand(self.conn, 555), (0, None))
        nanolib.check_out(self.conn, 1, 555)
        self.assertEqual(nanolib.book_demand(self.conn, 555), (1, date.today().isoformat()))
        self.assertEqual(nanolib.tracking_since(self.conn), date.today().isoformat())
        nanolib.init_db(nanolib.DB_PATH)                     # a restart must not reset the start date
        self.conn.execute("UPDATE meta SET value = '2026-01-05' WHERE key = 'tracking_since'")
        self.conn.commit()
        nanolib.init_db(nanolib.DB_PATH)
        self.assertEqual(nanolib.tracking_since(self.conn), "2026-01-05")


class Setup(DbTestCase):
    def test_data_files_exist(self):
        self.assertTrue((HERE / "data" / "schema.sql").is_file())
        self.assertTrue((HERE / "data" / "style.css").is_file())

    def test_init_is_safe_to_repeat(self):
        nanolib.init_db(nanolib.DB_PATH)                 # tables and rows from setUp survive
        nanolib.init_db(nanolib.DB_PATH)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM members").fetchone()[0], 3)
        names = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"books", "members", "loans", "holds"} <= names)

    def test_one_open_loan_per_book_is_enforced_by_the_schema(self):
        nanolib.check_out(self.conn, 1, 555)
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO loans (item_id, member_id, out_date, due_date) "
                              "VALUES (555, 2, '2026-01-01', '2026-01-22')")

    def test_pages_link_the_stylesheet_instead_of_inlining_it(self):
        text = nanolib.page("T", nanolib.Markup("<p>x</p>"))
        self.assertIn('href="/style.css"', text)
        self.assertNotIn("<style>", text)


class Templates(unittest.TestCase):
    """data/templates/*.html and render()."""

    def test_render_escapes_plain_text_but_not_markup(self):
        out = nanolib.render("msg", level="ok", text="<b>hi</b> & bye")
        self.assertIn("&lt;b&gt;hi&lt;/b&gt; &amp; bye", out)
        nested = nanolib.render("layout", title="T", body=out)          # output of render() is safe
        self.assertIn('<div class="msg ok">', nested)
        self.assertNotIn("&lt;div", nested)

    def test_markup_addition_escapes_plain_strings(self):
        total = nanolib.Markup("<i>a</i>") + "<script>"
        self.assertIsInstance(total, nanolib.Markup)
        self.assertEqual(total, "<i>a</i>&lt;script&gt;")
        self.assertEqual("<b>" + nanolib.Markup("<i>a</i>"), "&lt;b&gt;<i>a</i>")

    def test_dollar_signs_in_data_are_not_treated_as_placeholders(self):
        out = nanolib.render("msg", level="ok", text="costs $title and $$")
        self.assertIn("costs $title and $$", out)

    def test_a_missing_value_is_an_error_not_a_blank(self):
        with self.assertRaises(KeyError):
            nanolib.render("msg", level="ok")

    def test_pieces_inside_a_template_file(self):
        row = nanolib.render("overdue#row", member_id=1, name="Ann", room="12", phone="-",
                             item_id=5, title="T", due="Jan 01, 2026", days=3)
        self.assertTrue(row.lstrip().startswith("<tr>"))
        self.assertNotIn("<!--#", row)
        self.assertNotIn("Was due", row)                  # the page itself is not part of the piece

    def test_a_template_saved_with_a_byte_order_mark_still_renders_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "bom.html").write_bytes(b"\xef\xbb\xbf<p>Hello $who</p>\n")
            old, nanolib.TEMPLATE_DIR = nanolib.TEMPLATE_DIR, Path(tmp)
            try:
                self.assertEqual(nanolib.render("bom", who="Ann"), "<p>Hello Ann</p>\n")
            finally:
                nanolib.TEMPLATE_DIR = old

    def test_every_template_file_exists(self):
        names = {p.stem for p in (HERE / "data" / "templates").glob("*.html")}
        self.assertTrue({"layout", "msg", "home", "member_picker", "checkout", "checkin", "member",
                         "book_find", "book", "overdue", "addbook", "addmember"} <= names)

    def test_no_markup_is_left_in_the_python_file(self):
        source = (HERE / "nanolib.py").read_text(encoding="utf-8")
        for tag in ("<form", "<table", "<div", "<li>", "<tr>", "<a ", "<input", "<h2", "<ul"):
            self.assertNotIn(tag, source, "HTML belongs in data/templates, found " + tag)


class BulkLoader(DbTestCase):
    """loadbooks.py - the separate bulk-load program."""

    def write_csv(self, text):
        path = Path(self.tmp.name) / "books.csv"
        path.write_text(text, encoding="utf-8")
        return path

    def load(self, path, **kw):
        return loadbooks.import_books(self.conn, path, pause=0, out=lambda s: None, **kw)

    def test_import(self):
        path = self.write_csv("item_id,isbn,title,author\n"
                              "1001,978-0-593-24131-8,Immune,Philipp Dettmer\n"
                              "abc,,Bad Row,\n"
                              "1002,,No Isbn,Someone\n")
        loaded, filled, skipped, problems = self.load(path)
        self.assertEqual((loaded, filled, skipped), (2, 0, 0))
        self.assertEqual(len(problems), 1)
        self.assertEqual(nanolib.get_book(self.conn, 1001)["isbn"], "9780593241318")

    def test_rerun_skips_books_already_there_so_hand_edits_survive(self):
        path = self.write_csv("item_id,title\n1001,From The File\n")
        self.load(path)
        nanolib.save_book(self.conn, 1001, "", "Fixed By Hand", "", "", "", "")
        loaded, _, skipped, _ = self.load(path)
        self.assertEqual((loaded, skipped), (0, 1))
        self.assertEqual(nanolib.get_book(self.conn, 1001)["title"], "Fixed By Hand")

    def test_overwrite_replaces_existing_books(self):
        path = self.write_csv("item_id,title\n1001,From The File\n")
        nanolib.save_book(self.conn, 1001, "", "Old Title", "", "", "", "")
        self.load(path, overwrite=True)
        self.assertEqual(nanolib.get_book(self.conn, 1001)["title"], "From The File")

    def test_lookup_fills_blank_titles_and_flags_the_rest(self):
        calls = []

        def fake_lookup(isbn):
            calls.append(isbn)
            return ({"title": "Immune", "author": "Philipp Dettmer", "publisher": "Random House",
                     "published": "2021"} if isbn == "9780593241318" else None)

        real, loadbooks.lookup_isbn = loadbooks.lookup_isbn, fake_lookup
        try:
            path = self.write_csv("item_id,isbn,title\n"
                                  "1,9780593241318,\n"          # found
                                  "2,9780593241319,\n"          # bad check digit: no network call
                                  "3,9780306406157,\n"          # valid ISBN, Open Library has nothing
                                  "4,9780593241318,Typed Title\n")   # already has a title: no lookup
            loaded, filled, skipped, problems = self.load(path, lookup=True)
        finally:
            loadbooks.lookup_isbn = real
        self.assertEqual((loaded, filled), (4, 1))
        self.assertEqual(calls, ["9780593241318", "9780306406157"])
        self.assertEqual(nanolib.get_book(self.conn, 1)["author"], "Philipp Dettmer")
        self.assertEqual(nanolib.get_book(self.conn, 4)["title"], "Typed Title")
        self.assertEqual(len(problems), 2)
        self.assertIn("not a valid ISBN", problems[0])
        self.assertIn("not found", problems[1])

    def test_command_line_exit_codes(self):
        good = self.write_csv("item_id,title\n1,A\n")
        self.assertEqual(loadbooks.main([str(good)]), 0)
        bad = self.write_csv("item_id,title\nx,A\n")
        self.assertEqual(loadbooks.main([str(bad)]), 1)
        self.assertEqual(loadbooks.main([str(Path(self.tmp.name) / "missing.csv")]), 2)

    def test_importer_is_not_part_of_nanolib_any_more(self):
        self.assertFalse(hasattr(nanolib, "import_books"))


class WebScreens(DbTestCase):
    """Start the real server on a spare port and click through it."""

    def setUp(self):
        super().setUp()
        self.server = nanolib.LibraryServer((nanolib.HOST, 0), nanolib.Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def req(self, path, data=None, headers=None):
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        r = urllib.request.Request(url, data=body, headers=headers or {})
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")

    def test_pages_load(self):
        for path in ("/", "/checkout", "/checkin", "/member", "/book", "/overdue", "/addbook",
                     "/addmember", "/member?m=1", "/book?b=555", "/checkout?m=1", "/demand",
                     "/demand?days=90&order=high", "/demand?days=abc&limit=zzz", "/quit"):
            status, text = self.req(path)
            self.assertEqual(status, 200, path)
            self.assertIn("<h1>", text)

    def test_quit_asks_first_and_only_a_post_stops_the_program(self):
        _, text = self.req("/quit")                          # just looking: still running
        self.assertIn("Yes, quit the library", text)
        self.assertEqual(self.req("/")[0], 200)
        self.assertTrue(self.thread.is_alive())
        _, text = self.req("/quit", {})                      # confirmed
        self.assertIn("The library has stopped", text)
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())             # serve_forever has returned

    def test_quit_refuses_a_post_from_another_website(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.req("/quit", {}, headers={"Origin": "http://evil.example"})
        self.assertEqual(ctx.exception.code, 403)
        self.assertTrue(self.thread.is_alive())

    def test_an_idle_browser_connection_does_not_block_pages(self):
        """Browsers open spare connections and leave them silent; pages must still load."""
        idle = socket.create_connection((nanolib.HOST, self.port))
        try:
            status, _ = self.req("/")                        # would hang (and time out) if single-threaded
            self.assertEqual(status, 200)
        finally:
            idle.close()

    def test_a_second_copy_cannot_take_the_same_port(self):
        """On Windows HTTPServer's default let two programs share a port; serve() must refuse that."""
        with self.assertRaises(OSError):
            nanolib.LibraryServer((nanolib.HOST, self.port), nanolib.Handler)
        # and serve() on a busy port returns at once instead of running a second server
        nanolib.serve(self.port, open_browser=False)

    def test_stylesheet_is_served(self):
        url = "http://127.0.0.1:%d/style.css" % self.port
        with urllib.request.urlopen(url, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertTrue(resp.headers["Content-Type"].startswith("text/css"))
            self.assertIn("font-size", resp.read().decode("utf-8"))

    def test_stylesheet_is_get_only_and_host_checked(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.req("/style.css", headers={"Host": "evil.example"})
        self.assertEqual(ctx.exception.code, 403)

    def test_checkout_through_the_screens(self):
        _, text = self.req("/checkout?m=Ann")
        self.assertIn("Ann Adams", text)
        _, text = self.req("/checkout", {"member": "1", "item": "555"})
        self.assertIn("Checked out", text)
        _, text = self.req("/book?b=555")
        self.assertIn("Checked out to Ann Adams", text)
        _, text = self.req("/checkin", {"item": "555"})
        self.assertIn("Returned", text)

    def test_text_is_escaped(self):
        self.conn.execute("UPDATE members SET name = '<script>alert(1)</script>' WHERE member_id = 3")
        self.conn.commit()
        _, text = self.req("/member?m=3")
        self.assertNotIn("<script>alert", text)
        self.assertIn("&lt;script&gt;", text)

    def test_text_is_escaped_in_every_kind_of_list_and_message(self):
        evil = "<img src=x onerror=alert(1)>"
        self.conn.execute("UPDATE members SET name = ?, room = ? WHERE member_id = 1", (evil, evil))
        self.conn.execute("UPDATE books SET title = ?, author = ? WHERE item_id = 555", (evil, evil))
        self.conn.commit()
        nanolib.check_out(self.conn, 1, 555)
        nanolib.place_hold(self.conn, 2, 555)
        self.conn.execute("UPDATE loans SET due_date = '2020-01-01'")
        self.conn.commit()
        for path in ("/member?m=1", "/member?m=%3Cimg", "/book?b=555", "/book?b=%3Cimg", "/overdue",
                     "/demand", "/demand?order=%3Cimg", "/demand?days=%3Cimg",
                     "/checkout?m=1", "/addbook?b=555", "/addmember?m=1", "/checkout?m=zzz%3Cimg",
                     "/?note=%3Cimg+src%3Dx%3E&lvl=bad"):
            _, text = self.req(path)
            self.assertNotIn("<img", text, path)

    def test_every_template_piece_renders_with_real_data(self):
        """Loans, holds, overdue rows, search lists and the WorldCat button all show up."""
        nanolib.check_out(self.conn, 1, 555)                       # Ann has Immune
        nanolib.place_hold(self.conn, 2, 555)                      # Bob is waiting
        self.conn.execute("UPDATE loans SET due_date = '2020-01-01'")
        self.conn.commit()
        _, text = self.req("/member?m=1")                          # loan row + overdue flag
        for want in ("Immune", "OVERDUE", "Renew", "Books out (1)", "Holds (0)"):
            self.assertIn(want, text)
        _, text = self.req("/member?m=2")                          # hold row
        for want in ("Cancel hold", "waiting", "Holds (1)"):
            self.assertIn(want, text)
        _, text = self.req("/book?b=555")                          # status, hold item, details, link
        for want in ("Checked out to Ann Adams", "OVERDUE", "Bob Brown", "Philipp Dettmer",
                     "Look up on WorldCat", "q=bn%3A9780593241318"):
            self.assertIn(want, text)
        _, text = self.req("/overdue")                             # overdue row
        for want in ("Ann Adams", "Immune", "Days late", "Jan 01, 2020"):
            self.assertIn(want, text)
        _, text = self.req("/member?m=b")                          # several matches (Bob Brown, ...)
        self.assertIn("Bob Brown", text)
        self.conn.execute("INSERT INTO members (member_id, name) VALUES (9, 'Bea Bell')")
        self.conn.commit()
        _, text = self.req("/member?m=b")
        self.assertIn("Several matches", text)
        self.assertIn("Bea Bell", text)
        _, text = self.req("/book?b=e")                            # matches both Immune and Other Book
        self.assertIn("Several matches", text)
        self.assertIn("Other Book", text)
        _, text = self.req("/checkout?m=1")                        # loan_item in the checkout page
        self.assertIn("Immune", text)
        _, text = self.req("/addbook?b=555")                       # field pieces, pre-filled
        self.assertIn("Philipp Dettmer", text)
        _, text = self.req("/addmember?m=1")
        self.assertIn("Ann Adams", text)
        self.assertIn("checked", text)

    def test_add_book_and_member(self):
        status, text = self.req("/addbook", {"item_id": "777", "isbn": "", "title": "New Book",
                                             "author": "A", "publisher": "", "published": "",
                                             "notes": "", "action": "save"})
        self.assertIn("New Book", text)                       # redirected to the book page
        status, text = self.req("/addmember", {"member_id": "", "name": "Dee Dunn", "room": "7",
                                               "phone": "", "active": "1"})
        self.assertIn("Dee Dunn", text)

    def test_foreign_host_and_origin_refused(self):
        for headers in ({"Host": "evil.example"}, {"Origin": "http://evil.example"}):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.req("/checkin", {"item": "555"}, headers)
            self.assertEqual(ctx.exception.code, 403)

    def test_unknown_page(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.req("/nope")
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
