"""ARCHIVED tests for archive/isbn_lookup.py - paste into test_nanolib.py when the code is put back.
The Scanning class goes next to the other DbTestCase classes; the last method goes into WebScreens.
Both were passing (61 tests in total) when this was archived."""


class Scanning(DbTestCase):
    """The barcode on the back of a book is its ISBN, not the sticker number."""

    def test_isbn10_and_isbn13_forms(self):
        self.assertEqual(nanolib.isbn_variants("0306406152"), ["0306406152", "9780306406157"])
        self.assertEqual(nanolib.isbn_variants("9780306406157"), ["9780306406157", "0306406152"])
        self.assertEqual(nanolib.isbn_variants("9791234567896"), ["9791234567896"])   # 979: no ISBN-10
        self.assertEqual(nanolib.isbn_variants("080442957X")[1], "9780804429573")

    def test_scanned_isbn_finds_the_book(self):
        self.assertEqual(nanolib.resolve_item(self.conn, "9780593241318", "out"), (555, None))
        self.assertEqual(nanolib.resolve_item(self.conn, " 978-0-593-24131-8 ", "in"), (555, None))

    def test_barcode_matches_a_book_catalogued_with_its_isbn10(self):
        nanolib.save_book(self.conn, 600, "0306406152", "Old Style", "", "", "", "")
        self.assertEqual(nanolib.resolve_item(self.conn, "9780306406157", "out"), (600, None))

    def test_sticker_number_still_works_and_wins(self):
        self.assertEqual(nanolib.resolve_item(self.conn, "556", "out"), (556, None))
        self.assertEqual(nanolib.resolve_item(self.conn, "9999", "out"), (9999, None))   # check_out reports it

    def test_unknown_or_bad_input(self):
        item, problem = nanolib.resolve_item(self.conn, "9780306406157", "out")           # valid, not ours
        self.assertIsNone(item)
        self.assertIn("No book in the library has ISBN 9780306406157", problem)
        self.assertIn("not a book number or ISBN", nanolib.resolve_item(self.conn, "hello", "out")[1])
        item, problem = nanolib.resolve_item(self.conn, "9780593241319", "out")              # misread
        self.assertIsNone(item)
        self.assertIn("check digit is wrong", problem)

    def test_two_copies_of_one_isbn(self):
        nanolib.save_book(self.conn, 777, "9780593241318", "Immune", "Philipp Dettmer", "", "", "")
        nanolib.check_out(self.conn, 1, 555)
        self.assertEqual(nanolib.resolve_item(self.conn, "9780593241318", "out"), (777, None))   # the free one
        self.assertEqual(nanolib.resolve_item(self.conn, "9780593241318", "in"), (555, None))    # the one out
        nanolib.check_out(self.conn, 2, 777)
        item, problem = nanolib.resolve_item(self.conn, "9780593241318", "out")                  # none free
        self.assertIsNone(item)
        self.assertIn("checked out", problem)
        nanolib.check_in(self.conn, 555)
        nanolib.check_in(self.conn, 777)
        item, problem = nanolib.resolve_item(self.conn, "9780593241318", "out")                  # both free
        self.assertIsNone(item)
        self.assertIn("2 copies share ISBN", problem)
        self.assertIn("555, 777", problem)

    def test_find_a_book_by_barcode_too(self):
        nanolib.save_book(self.conn, 600, "0306406152", "Old Style", "", "", "", "")
        self.assertEqual(nanolib.find_books(self.conn, "9780306406157")[0]["item_id"], 600)


# --- add this method to class WebScreens ---
#
#     def test_scan_the_isbn_at_the_desk(self):
#         _, text = self.req("/checkout", {"member": "1", "item": "9780593241318"})
#         self.assertIn("Checked out &#x27;Immune&#x27; to Ann Adams", text)
#         _, text = self.req("/checkin", {"item": "9780593241318"})
#         self.assertIn("Returned &#x27;Immune&#x27;", text)
#         _, text = self.req("/checkin", {"item": "9780306406157"})
#         self.assertIn("No book in the library has ISBN", text)
