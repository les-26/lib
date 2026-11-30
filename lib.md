planning a simple library system software. 
### Current System ###
About 10,000 books in system. They have been given unique random numbers for each item. 
they have a sticker with that number.
 they have library members. a book can be checked out/checked in/holds. 
 identify when and which member has it.
 ### Requirements ###
 Must run on Windows 10 and Windows 11.
 Only one PC runs the system (no network/multi-user needed).
 Code in Python 3, standard library only (sqlite3 built in), no extra packages.
 Desktop icon the user double-clicks to start the program: a shortcut that runs a small
 PowerShell (or .bat) launcher doing `python x.py` (x = the main script). Should also open the
 screen/browser automatically. Note: double-clicking a bare .ps1 opens it in Notepad, so the icon
 must be a .lnk shortcut to powershell.exe (or a .bat).
 Assume Python 3 is already installed on the PC (user will install it manually if needed). No .exe packaging.
 Member key is a typed number (not a barcode); show the member's name to confirm.
 ### Code (first version built) ###
 nanolib.py        the program (stdlib only). Local web screen on http://127.0.0.1:8765/
 initdb.py         one-time setup: creates nanolib.db + tables from data/schema.sql, purges old
                   returned-loan history. Run automatically at start-up (or alone: python initdb.py)
 data/schema.sql   the CREATE TABLE statements (edit here to change the database layout)
 data/style.css    the screen styles; pages link to it as /style.css (edit + refresh to see changes)
 data/templates/   the HTML for every screen, one file per screen (layout, home, checkout, checkin,
                   member, member_picker, book, book_find, overdue, addbook, addmember, msg).
                   $name = a value filled in by nanolib.py (HTML-escaped automatically).
                   A file can hold extra pieces after a "<!--# piece -->" line (rows, list items);
                   nanolib.py uses them as render("overdue#row", ...). Edit + refresh to see
                   changes, no restart. nanolib.py itself contains no HTML (a test checks that).
                   To keep a literal $ in a template write $$.
 start_library.ps1 what the desktop icon runs: finds Python 3 (py -3, python, python3; skips the
                   Microsoft Store stub) and runs `python nanolib.py` from this folder. Shows a
                   plain message if Python is missing or the program crashes. The window stays open
                   while the library is in use. To stop: the red Quit button at the bottom of the
                   home page (asks "Yes, quit" first; the window then closes itself), or just close
                   this window. Closing only the browser tab does NOT stop the program.
 make_shortcut.ps1 makes the desktop icon "Library" (a .lnk to powershell.exe -File
                   start_library.ps1) with the picture data\library.ico (built from bookhouse.jpg).
                   Run ONCE on the library PC after copying the folder there (a shortcut remembers
                   its folder, so re-run it if the folder moves):
                   powershell -ExecutionPolicy Bypass -File .\make_shortcut.ps1
                   Clicking the icon twice is harmless: the second start just opens the browser.
 archive/          code taken out of the program but kept (isbn_lookup.py + tests)
 loadbooks.py      SEPARATE bulk loader: CSV -> database (see Import below)
 test_nanolib.py   unit tests (no internet needed)
 requirements.txt  no third-party packages needed
 .venv             virtual env (activate: .\.venv\Scripts\Activate.ps1)
 Run:    python nanolib.py            (opens the browser; data in nanolib.db next to the script)
 Import: python loadbooks.py books.csv [--lookup] [--overwrite]
         cols: item_id,isbn,title,author,publisher,published,notes (header row; only item_id required)
         Re-runnable: books already in the DB with a title are skipped (hand edits survive; an
         interrupted --lookup run resumes). --overwrite replaces them. --lookup pauses 1 s per
         book (10,000 books = about 3 hours); bad/unknown ISBNs are listed as PROBLEM lines.
         Exit code 0 = clean, 1 = some rows need hand entry, 2 = file not readable.
 Test:   python -m unittest -v
 Defaults used (questions still open): loan 21 days, renewals allowed, returned-loan history
   kept 30 days, one PC. Not built yet: backup button, printable lists.
 Demand report (/demand, button on the home page): for each book, checkouts / renewals / holds in
   the last 3, 6, 12 or 24 months and the date it last went out; sorted least borrowed first (the
   candidates when shelves are full) or most borrowed first (what to renew / buy more of). The book
   screen also shows "Borrowed, last 12 months". Data is in table usage_log (item, date, out/renew/
   hold) with NO member column, so it is not a reading history of anyone and is kept for years;
   `loans` is still trimmed after 30 days. Counting starts the day the database is first created
   (meta.tracking_since) - the old CLZ app's history is not imported - so the report only means
   much after several months. Holds placed = unmet demand (a book people wait for).
 ### Import of the existing 3,500 books (from the CLZ app) ###
 Will arrive as a CSV. loadbooks.py needs item_id (the sticker number) + optional isbn,title,author,
   publisher,published,notes. UNKNOWN: which CLZ column holds the sticker number (CLZ has a free
   "custom fields" feature, or it may be in "Index"/"Barcode"/"Notes"), and what CLZ calls its
   columns (CLZ lets you pick the fields at export). Ask the friend for the CSV header row +
   3 sample lines, or export with the fields renamed, then map them (small change in loadbooks.py).
   CLZ already has titles/authors, so --lookup (Open Library, 1 s/book) is probably not needed.
 ### CLZ Books (clz.com/books) - the app being replaced ###
 Checked 2026-11-27. Subscription product (no one-time purchase listed): CLZ Books Web (Windows &
   macOS, in a browser) $39.95/yr; Mobile (iOS/Android) $19.95/yr; both $49.90/yr. Data sits in CLZ
   Cloud; 40 million ISBNs recognised, ISBN scan by phone camera. It is a COLLECTION catalogue for
   one owner (what I own, wish list, duplicates, reading progress, market value), not a lending
   library: its desktop Book Collector has a Loan Manager (loan date/due/return/loaner/notes, per
   its manual), but I found no members database, holds or member-number check-out on its pages
   (not proven absent - ask the friend how they lend books today). Export: CLZ Cloud website -> Import/Export -> Export to CSV/TXT, choose the fields.
   Not confirmed: whether loan data is in that export, and the 3,500-book subscription is the
   same price (no per-book charge seen).
   Things CLZ does that nanolib does not: cover images, genres/subjects, "Update from Core" data
   refresh, collections/locations, custom fields, mobile app, cloud sync/backup. Worth asking the
   friend which of these they actually use (covers? genre lists? shelf location?).
 ### Barcode scanners (Windows PC) ###
 Fine with the current program: a USB scanner in "keyboard wedge" mode types the number plus Enter
   into whatever field has focus, so the check-out/check-in boxes already work with it. No driver,
   no code change. Plug in, click the box, scan. (Check the model is HID/keyboard mode - the default.)
 DECISION (user): the stickers stay as they are (a printed number, no barcode), and the ISBN
   barcode exists only on the back of books, so a scanner will PROBABLY NOT BE USED. Staff type the
   sticker number (and the member number) into the existing fields; the screen names the book and
   member so a typo is visible. The scanner notes below are only for reference if that changes.
   Check-out/check-in take ONLY the sticker number. An earlier version also accepted an ISBN there
   (typed or scanned, incl. ISBN-10/13 matching and two-copies handling); it was removed from
   nanolib.py but saved in archive/isbn_lookup.py with its tests in archive/isbn_lookup_tests.py
   and re-install steps at the top of the first file.
 1D vs 2D: all of these read a book's EAN-13. A 1D laser/CCD is fine for clean barcodes; a 2D
   imager copes better with worn, curved or shrink-wrapped covers and reads at angles, so it is the
   safer pick for older books. Test any scanner on a few worn paperbacks before relying on it.
 Prices seen 2026-11-27 (US, snapshots - check before buying; Amazon blocks automated lookup so
   it was not checked):
   Netum L5 USB 2D, wired                  $29.99  netum.net (budget, unknown durability)
   Netum C750 2D, wireless/USB dongle      $55-70  Walmart $55.09, Newegg $69.99
   Honeywell Voyager 1250g 1D, USB         $116-135 SHI $116, CDW $120 (kit with stand $129-136)
   Zebra DS2208 2D, USB kit                $193-215 CDW $193-208, SHI $199-214 (5-year warranty)
   Barcode labels: adhesive labels + printing are a separate cost (not priced yet).
 Suggestion: a $30-70 wired/dongle scanner is enough for one desk; the $120-200 commercial models
   buy durability and warranty. Wired USB is simpler than Bluetooth for non-technical staff.
 ### ideas  ###
 book record has an ISBN#. can bring up worldcat.org record for that book
 Worldcat link format (from user): https://search.worldcat.org/search?q=bn%3A<ISBN>
   (bn%3A = "bn:" = search by ISBN; example ISBN 9780593241318). The site also adds optional
   filters, e.g. &itemSubType=book-printbook&itemSubTypeModified=book-printbook&inLanguage=eng
   — probably leave those off so any edition is found. search.worldcat.org also has a search box.
 Store ISBN as digits only (no dashes/spaces) so links are consistent.
 ### Book data lookup by ISBN (APIs) ###
 WorldCat Search API v2 (OCLC): NOT practical. Limited to OCLC member institutions; production
   key needs an OCLC Services Account (a free WorldCat.org account only gets sandbox keys).
   Only worth it if the home's library is an OCLC member. Usage limits not confirmed.
   https://www.oclc.org/developer/support/eligibility.en.html
 Open Library API: free, no key. Title/author/publisher by ISBN. Patchy for obscure books.
   https://openlibrary.org/dev/docs/api/books   e.g. https://openlibrary.org/isbn/<ISBN>.json
 Google Books API: free; docs expect an API key (needs Google Cloud account); keyless quota
   is very low. https://www.googleapis.com/books/v1/volumes?q=isbn:<ISBN>
   https://developers.google.com/books/docs/v1/using
 Plan: keep the plain Worldcat link on the book screen (no API). Use Open Library (Google Books
   as fallback) ONCE at import time to fill title/author, and store the results, so the
   library PC needs no internet for daily use. Python urllib + json only (no extra packages).
   Exact field names/behaviour not yet verified against the docs - check when coding.
 ### Open Library - tested findings (sample ISBN 9780593241318 = "Immune", Philipp Dettmer) ###
 Reference sample of the /isbn/<ISBN>.json output: isbn.json (in this folder). Use it as a test
   fixture so the parsing code can be written and tested without internet access.
 Reference sample of the PREFERRED one-call Books API output (jscmd=data): isbn_books_api.json.
 Fields to keep from the Books API: title, subtitle, authors[].name, publishers[].name,
   publish_date, and identifiers.isbn_13 / isbn_10 (used to verify the ISBN matches).
   Skip: subjects (noisy), covers, excerpts, classifications.
 GET https://openlibrary.org/isbn/<ISBN>.json works, no key. It REDIRECTS (HTTP 200 after
   redirect) to /books/OL...M.json - code must follow redirects (urllib does by default).
   Fields seen: title, subtitle, full_title, publishers[], publish_date, number_of_pages,
   physical_format, isbn_10[], isbn_13[], oclc_numbers[], dewey_decimal_class, lc_classifications.
 "authors" there holds only an ID (/authors/OL9190226A), NOT a name. Two ways to get the name:
   (a) 2nd request https://openlibrary.org/authors/OL9190226A.json -> "name": "Philipp Dettmer"
   (b) PREFERRED, one request:
       https://openlibrary.org/api/books?bibkeys=ISBN:<ISBN>&format=json&jscmd=data
       -> JSON keyed "ISBN:<ISBN>" with title, subtitle, authors[{name}], publishers[{name}],
          publish_date, number_of_pages, subjects, cover, identifiers (tested, works).
 "contributors" = illustrators/designers/photographers, NOT authors - ignore for author field.
 GOTCHA (CORRECTED - an earlier note here was wrong): a made-up ISBN (9780000000000) does NOT
   return "not found". Open Library really has that number attached to an unrelated French book
   ("Bertrand Barere", OL43330841M) - the public edits the catalog, so bad data exists. (I earlier
   claimed that record had no title; I had only looked at the first 300 bytes.) So in the import:
   - validate the ISBN CHECK DIGIT first (9780000000000 fails it) and skip the lookup if invalid;
   - still treat a record with no title as "not found", and check the asked-for ISBN is in the
     record's isbn_10/isbn_13 list;
   - spot-check imported titles - a matching record can still be wrong.
 isbn_13 can list more than one ISBN for the same edition.
 The record has oclc_numbers -> possible exact-edition Worldcat link by OCLC number
   (e.g. https://search.worldcat.org/search?q=no%3A1240829274) - NOT yet tested. The plain
   ISBN link (q=bn%3A<ISBN>) is the one known to work.
 Send a User-Agent identifying the program (generic name, no personal details) and pause briefly
   between requests during the one-time import. Rate limits not confirmed.
 ### use a simple data base  ###
 ## books ##
 ISBN 
 date checked out/due/
holds

Given member, what books do they have checked out    
   holds
   
## member ##
name
address   
phone #
Key (like a card number)

