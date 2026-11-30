"""ARCHIVED - not used by nanolib.  Kept in case scanning ISBN barcodes at the desk is wanted later.

What it did: let the check-out / check-in box accept the ISBN (typed, or scanned from the barcode on
the back of a book) as well as the sticker number.  A number that matches a sticker always won;
otherwise a valid ISBN found the book (also when the catalogue held the ISBN-10 form), picking the
copy on the shelf (check-out) or on loan (check-in) when several copies shared an ISBN, and asking
for the sticker number if that was still ambiguous.

To put it back into nanolib.py
  1. Copy isbn_variants() next to isbn_ok(), and books_by_isbn() + resolve_item() right after
     find_books().
  2. In find_books(), replace the exact ISBN query
         found = many(conn, "SELECT * FROM books WHERE isbn = ? ORDER BY item_id", isbn)
     with   found = books_by_isbn(conn, isbn)
  3. In h_checkout() and h_checkin(), replace the lines that start with `item = parse_number(p["item"])`
     (and the `level, text = ...` line after it) with the two lines shown at the bottom of this file.
  4. Optionally change the two box labels in data/templates/checkout.html and checkin.html to
     "Scan the barcode on the back of the book (or type the sticker number)".
  5. Copy the tests from archive/isbn_lookup_tests.py into test_nanolib.py.

The functions below use names that already exist in nanolib.py: many, one, get_book, open_loan,
parse_number, clean_isbn, isbn_ok.
"""


def isbn_variants(isbn):
    """The ISBN-10 and ISBN-13 forms of the same book (a barcode always gives the 13-digit form,
    but the catalogue may hold the 10-digit one).  Returns a list; a bad ISBN gives just itself."""
    if len(isbn) == 10 and isbn[:9].isdigit():
        core = "978" + isbn[:9]
        check = (10 - sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(core)) % 10) % 10
        return [isbn, core + str(check)]
    if len(isbn) == 13 and isbn.isdigit() and isbn.startswith("978"):
        core = isbn[3:12]
        check = (11 - sum((10 - i) * int(d) for i, d in enumerate(core)) % 11) % 11
        return [isbn, core + ("X" if check == 10 else str(check))]
    return [isbn]


def books_by_isbn(conn, isbn):
    variants = isbn_variants(isbn)
    return many(conn, "SELECT * FROM books WHERE isbn IN (%s) ORDER BY item_id" % ",".join("?" * len(variants)),
                *variants)


def resolve_item(conn, text, want):
    """Turn what was typed or scanned into a book number: (item_id, None) or (None, problem text).
    The sticker number wins if it matches a book.  Otherwise a valid ISBN (the barcode on the back)
    finds the book; `want` is "out" or "in" and picks the copy that is on the shelf or on loan when
    several copies share an ISBN.  If that still leaves more than one, the sticker number is needed."""
    text = (text or "").strip()
    number = parse_number(text)
    if number is not None and get_book(conn, number) is not None:
        return number, None
    isbn = clean_isbn(text)
    if isbn and isbn_ok(isbn):
        copies = books_by_isbn(conn, isbn)
        if not copies:
            return None, "No book in the library has ISBN %s. If it is new, use 'Add a book'." % isbn
        if len(copies) > 1:
            on_loan = [b for b in copies if open_loan(conn, b["item_id"]) is not None]
            copies = on_loan if want == "in" else [b for b in copies if b not in on_loan]
        if len(copies) == 1:
            return copies[0]["item_id"], None
        if not copies:
            return None, ("Every copy with ISBN %s is %s. Type the sticker number instead."
                          % (isbn, "on the shelf" if want == "in" else "checked out"))
        return None, ("%d copies share ISBN %s (numbers %s). Type the sticker number of the one "
                      "in your hand." % (len(copies), isbn, ", ".join(str(b["item_id"]) for b in copies)))
    if len(isbn) == 13 and isbn[:3] in ("978", "979"):
        return None, "That looks like an ISBN but its check digit is wrong (a misread?). Scan it again."
    if number is not None:
        return number, None                    # let check_out/check_in say "no book numbered N"
    return None, "'%s' is not a book number or ISBN." % text


# The two handler lines (step 3).  In h_checkout; in h_checkin use "in" and check_in(conn, item).
#
#         item, problem = resolve_item(conn, p["item"], "out")
#         level, text = ("bad", problem) if problem else check_out(conn, member["member_id"], item)
