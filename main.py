"""Terminal interface for NCL-Coll Library. Run with: py main.py

The menu handles input/output only; all library rules and algorithms live in
library.py. This keeps the core application reusable and easy to unit test.
"""

import argparse
import csv
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from pprint import pprint

from library import (CSVStorage, DAILY_FINE_PENCE, LOAN_PERIOD_DAYS,
                     loading_benchmark, isbn_benchmark, search_benchmark,
                     waitlist_benchmark, sorting_benchmark, sample_books,
                     merge_sort, timed, money)

ROOT = Path(__file__).resolve().parent
PAGE_SIZE = 20

BOOK_COLUMNS = ("ISBN", "Title", "Author", "Genre", "Avail/Total", "Loans")
BOOK_WIDTHS = (13, 32, 22, 20, 11, 5)
LOAN_COLUMNS = ("Loan ID", "Member", "ISBN", "Borrowed", "Due", "Returned", "Status", "Late", "Fine")
LOAN_WIDTHS = (9, 7, 13, 10, 10, 10, 8, 5, 9)


def heading(title):
    print(f"\n{'=' * 65}\n{title:^65}\n{'=' * 65}")


def elapsed(ns):
    return f"{ns / 1_000_000_000:.9f} s ({ns / 1000:.3f} µs)"


def show_time(label, ns):
    print(f"{label}: {elapsed(ns)}")


def date_text(value):
    return value.strftime("%d/%m/%Y") if value else "-"


def cell(value, width):
    text = str(value)
    return (text if len(text) <= width else text[:width - 1] + "…").ljust(width)


def print_table(headers, rows, widths):
    """Format one record per horizontal row, independently of its data structure."""
    print(" | ".join(cell(header, width) for header, width in zip(headers, widths)))
    print("-" * (sum(widths) + 3 * (len(widths) - 1)))
    for row in rows:
        print(" | ".join(cell(value, width) for value, width in zip(row, widths)))


def paginate(title, headers, rows, widths):
    """Reusable 20-row page view. N = next, B = back, E = exit to parent menu.

    Rows are prepared before paging. Slicing the next 20 is bounded O(20),
    regardless of the total catalogue size. The full result may cost O(R).
    """
    if not rows:
        heading(title)
        print("No matching records.")
        return
    page = 0
    pages = (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE
    while True:
        first = page * PAGE_SIZE
        last = min(first + PAGE_SIZE, len(rows))
        heading(title)
        print_table(headers, rows[first:last], widths)
        print(f"\nShowing records {first + 1:,}–{last:,} of {len(rows):,} | Page {page + 1}/{pages}")
        commands = (["[N] Next"] if page + 1 < pages else []) + (["[B] Back"] if page else []) + ["[E] Exit to menu"]
        print("   ".join(commands))
        choice = input("Enter choice: ").strip().lower()
        if choice == "e" or choice == "0":
            return
        if choice == "n" and page + 1 < pages:
            page += 1
        elif choice == "b" and page:
            page -= 1
        else:
            print("Choose an available page option.")


def book_rows(books):
    return [(b.isbn, b.title, b.author, b.genre, f"{b.available_copies}/{b.total_copies}", b.times_borrowed) for b in books]


def view_books(books, title="LIBRARY BOOKS"):
    paginate(title, BOOK_COLUMNS, book_rows(books), BOOK_WIDTHS)


def member_details(library, member_id):
    member, active, inactive, accrued = library.member_summary(member_id)
    heading("MEMBER DETAILS")
    print(f"Member ID: {member.member_id}\nName: {member.name}")
    print(f"Active loans: {active} | Inactive loans: {inactive}")
    print(f"Outstanding fines: {money(member.fines_pence)} | Accrued overdue fines: {money(accrued)}")
    print(f"Total fines: {money(member.fines_pence + accrued)}")
    print(f"Books waiting for: {len(library.member_waitlists.get(member.member_id, ())) }")
    return member


def view_members(library):
    while True:
        heading("VIEW MEMBERS")
        print("1. View all members\n2. View member by ID\n0. Back")
        choice = input("Enter choice: ").strip()
        if choice == "0":
            return
        if choice == "1":
            rows = []
            for member_id in sorted(library.members):
                m, active, _, accrued = library.member_summary(member_id)
                rows.append((m.member_id, m.name, active, money(m.fines_pence), money(accrued), money(m.fines_pence + accrued)))
            paginate("REGISTERED MEMBERS", ("Member", "Name", "Borrowed", "Outstanding", "Accrued", "Total fines"), rows,
                     (8, 25, 9, 12, 10, 12))
        elif choice == "2":
            try:
                member = member_details(library, input("Enter Member ID: "))
                records = library.loans_for("active", member_id=member.member_id)
                show_loans(library, records, "CURRENTLY BORROWED BOOKS", member_view=True)
            except ValueError as error:
                print(f"Error: {error}")
        else:
            print("Invalid choice.")


def search_books(library):
    fields = {"1": "isbn", "2": "title", "3": "author", "4": "genre", "5": "availability"}
    while True:
        heading("SEARCH BOOKS")
        print("1. ISBN\n2. Title\n3. Author\n4. Genre\n5. Availability\n6. Multiple parameters\n0. Back")
        print("Text searches are exact and case-insensitive.")
        choice = input("Enter choice: ").strip()
        if choice == "0":
            return
        filters = {}
        if choice in fields:
            field = fields[choice]
            prompt = "Enter Availability (Available/Unavailable): " if field == "availability" else f"Enter {field.upper() if field == 'isbn' else field.title()}: "
            filters[field] = input(prompt)
        elif choice == "6":
            print("Enter at least one parameter. Press Enter to skip a field.")
            for field in fields.values():
                prompt = "Availability (Available/Unavailable)" if field == "availability" else field.upper() if field == "isbn" else field.title()
                value = input(f"Enter {prompt}: ").strip()
                if value:
                    filters[field] = value
        else:
            print("Invalid choice.")
            continue
        try:
            records, ns = timed(lambda: library.search(filters))
            print(f"\nResults found: {len(records):,}")
            if len(filters) > 1:
                print("Algorithm: Indexed search + set intersection | Dictionary and Set")
            elif "isbn" in filters:
                print("Algorithm: Hash lookup | Dictionary | Average O(1)")
            else:
                print("Algorithm: Indexed search | Dictionary and Set | Average O(1 + R)")
            show_time("Search time (excludes sorting/printing)", ns)
            # Keep search timing independent from presentation ordering.
            view_books(sorted(records, key=lambda b: b.isbn), "SEARCH RESULTS")
        except ValueError as error:
            print(f"Error: {error}")


def add_book(library):
    heading("ADD NEW BOOK")
    isbn = input("Enter 13-digit ISBN: ")
    title = input("Enter Book Title: ")
    author = input("Enter Author: ")
    genre = input("Enter Genre: ")
    quantity = int(input("Enter Number of Copies: "))
    book, ns = timed(lambda: library.add_book(isbn, title, author, genre, quantity))
    print(f"Added {book.title} ({book.isbn}); {book.available_copies}/{book.total_copies} copies available.")
    print("Book dictionary and all search indexes updated in memory.")
    show_time("Add book time", ns)


def show_allocations(allocated):
    for loan in allocated:
        print(f"FIFO: {loan.member_id} removed from the waitlist and automatically loaned the book ({loan.loan_id}).")


def add_copies(library):
    heading("ADD COPIES")
    book = library.get_book(input("Enter ISBN: "))
    before = (book.available_copies, book.total_copies)
    quantity = int(input("Enter Additional Copies: "))
    allocated, ns = timed(lambda: library.add_copies(book.isbn, quantity))
    print(f"{book.title}: {before[0]}/{before[1]} available before -> {book.available_copies}/{book.total_copies} after.")
    show_allocations(allocated)
    show_time("Add copies time (includes FIFO allocation)", ns)


def borrow_book(library):
    heading("BORROW BOOK")
    member_id = input("Enter Member ID: ")
    book = library.get_book(input("Enter ISBN: "))
    before = book.available_copies
    (kind, result), ns = timed(lambda: library.borrow(member_id, book.isbn))
    if kind == "loan":
        print(f"Book borrowed successfully. Loan {result.loan_id}; due {date_text(result.due_date)}.")
        print(f"Available copies: {before} -> {book.available_copies} | Times borrowed: {book.times_borrowed}")
    else:
        print(f"Book unavailable. Member added to the waitlist at position {result}.")
        print(f"Queue: Front -> {list(library.waitlists[book.isbn])} <- Rear" if result <= 20 else f"Queue size: {result}")
    show_time("Borrow / enqueue time", ns)


def return_book(library):
    heading("RETURN BOOK")
    member_id = input("Enter Member ID: ")
    book = library.get_book(input("Enter ISBN: "))
    before, old_queue = book.available_copies, len(library.waitlists.get(book.isbn, ()))
    (loan, fine, allocated), ns = timed(lambda: library.return_book(member_id, book.isbn))
    print(f"Loan {loan.loan_id}: Active -> Inactive. Return date: {date_text(loan.return_date)}.")
    print(f"Late fine added to outstanding balance: {money(fine)}")
    show_allocations(allocated)
    print(f"Available copies: {before} -> {book.available_copies}")
    print(f"Waiting requests for this book: {old_queue} -> {len(library.waitlists.get(book.isbn, ()))}")
    print(f"Times borrowed: {book.times_borrowed}")
    show_time("Return time (includes fine and FIFO allocation)", ns)


def show_loans(library, records, title, member_view=False):
    # In a member-specific view the member is already identified above the
    # table, so show the book title in place of the repeated member ID.
    headers = LOAN_COLUMNS if not member_view else (LOAN_COLUMNS[0], "Book title", *LOAN_COLUMNS[2:])
    widths = LOAN_WIDTHS if not member_view else (LOAN_WIDTHS[0], 30, *LOAN_WIDTHS[2:])
    rows = [(l.loan_id, library.books[l.isbn].title if member_view else l.member_id,
             l.isbn, date_text(l.borrowed_date), date_text(l.due_date),
             date_text(l.return_date), l.status, l.days_late(library.today), money(l.fine(library.today))) for l in records]
    paginate(title, headers, rows, widths)


def view_loans(library):
    options = {"1": ("all", "ALL LOANS"), "2": ("active", "ACTIVE LOANS"),
               "3": ("inactive", "INACTIVE LOANS"), "4": ("overdue", "OVERDUE ACTIVE LOANS")}
    while True:
        heading("VIEW LOANS")
        print("1. View All Loans\n2. View Active Loans\n3. View Inactive Loans\n4. View Overdue Loans\n5. View Loans by Member ID\n6. View Loans by ISBN\n0. Back")
        choice = input("Enter choice: ").strip()
        try:
            if choice == "0":
                return
            if choice in options:
                status, title = options[choice]
                records, ns = timed(lambda: library.loans_for(status))
            elif choice == "5":
                member = member_details(library, input("Enter Member ID: "))
                records, ns = timed(lambda: library.loans_for(member_id=member.member_id))
                title = f"LOAN HISTORY — {member.member_id}"
            elif choice == "6":
                book = library.get_book(input("Enter ISBN: "))
                print(f"Book: {book.title}")
                records, ns = timed(lambda: library.loans_for(isbn=book.isbn))
                title = f"LOAN HISTORY — {book.isbn}"
            else:
                print("Invalid choice.")
                continue
            print(f"Results: {len(records):,} | Newest borrowed date first (Merge Sort)")
            show_time("Retrieve and sort loans", ns)
            show_loans(library, records, title, member_view=(choice == "5"))
        except ValueError as error:
            print(f"Error: {error}")


def view_waitlists(library):
    while True:
        heading("VIEW WAITLISTS")
        print("1. View All Waitlists\n2. View Waitlist by ISBN\n3. View Waitlists by Member ID\n0. Back")
        choice = input("Enter choice: ").strip()
        try:
            if choice == "0":
                return
            if choice == "1":
                rows = [(isbn, library.books[isbn].title, len(queue), library.books[isbn].available_copies)
                        for isbn, queue in sorted(library.waitlists.items())]
                print(f"Books with queues: {len(rows)} | Waiting requests: {len(library.waitlist_dates)} | Unique waiting members: {len(library.member_waitlists)}")
                paginate("ALL WAITLISTS", ("ISBN", "Book", "Waiting", "Available"), rows, (13, 38, 8, 9))
            elif choice == "2":
                book = library.get_book(input("Enter ISBN: "))
                records, ns = timed(lambda: library.waitlist_for_book(book.isbn))
                print(f"{book.title} | Available: {book.available_copies}/{book.total_copies}")
                print("FIFO: first row is the front of the deque.")
                if len(records) <= 20:
                    print(f"Front -> {[member_id for _, member_id, _ in records]} <- Rear")
                show_time("Waitlist retrieval", ns)
                rows = [(p, m, library.members[m].name, date_text(joined)) for p, m, joined in records]
                paginate("BOOK WAITLIST", ("Position", "Member", "Name", "Joined"), rows, (8, 8, 26, 10))
            elif choice == "3":
                member = library.get_member(input("Enter Member ID: "))
                records, ns = timed(lambda: library.waitlists_for_member(member.member_id))
                print(f"{member.name} ({member.member_id}) | Waiting for {len(records)} book(s)")
                show_time("Find queues and current positions", ns)
                rows = [(isbn, library.books[isbn].title, position, size, date_text(joined)) for isbn, position, size, joined in records]
                paginate("MEMBER WAITLISTS", ("ISBN", "Book", "Position", "Queue size", "Joined"), rows, (13, 38, 8, 10, 10))
            else:
                print("Invalid choice.")
        except ValueError as error:
            print(f"Error: {error}")


def most_borrowed(library):
    records, ns = timed(lambda: library.sorted_books("popularity"))
    records = [book for book in records if book.times_borrowed > 0]
    print("Merge Sort | O(N log N) time, O(N) extra space | Ties ordered by ISBN")
    show_time("Rank catalogue", ns)
    rows = [(i, b.isbn, b.title, b.times_borrowed) for i, b in enumerate(records, 1)]
    paginate("MOST BORROWED BOOKS", ("Rank", "ISBN", "Book", "Times borrowed"), rows, (6, 13, 40, 15))


def inspect_structures(library):
    """Show actual Python containers (or bounded samples), not invented examples."""
    while True:
        heading("VIEW DATA STRUCTURES")
        print("1. Book dictionary\n2. Member dictionary\n3. Loan dictionary and active loan set\n4. Book search indexes\n5. Waiting deque and membership set\n6. Member loan/waitlist indexes\n7. List and sorted list (search demonstration)\n0. Back")
        choice = input("Enter choice: ").strip()
        try:
            if choice == "0":
                return
            if choice == "1":
                book = library.get_book(input("Enter ISBN: "))
                print("dict: ISBN -> Book object (attributes shown as a dictionary)")
                pprint({book.isbn: asdict(book)}, sort_dicts=False)
            elif choice == "2":
                member = library.get_member(input("Enter Member ID: "))
                print("dict: Member ID -> Member object")
                pprint({member.member_id: asdict(member)}, sort_dicts=False)
            elif choice == "3":
                loan_id = input("Enter Loan ID (e.g. L0001): ").strip().upper()
                if loan_id not in library.loans:
                    raise ValueError("Loan ID not found.")
                pprint({loan_id: asdict(library.loans[loan_id])}, sort_dicts=False)
                print(f"Loan in active_loans set: {loan_id in library.active_loans}")
                print(f"Loan in inactive_loans set: {loan_id in library.inactive_loans}")
            elif choice == "4":
                print("Fields: title, author, genre, availability")
                field = input("Enter index field: ").strip().lower()
                if field not in library.indexes:
                    raise ValueError("Unknown index field.")
                value = input(f"Enter {field}: ").strip().casefold()
                ids = library.indexes[field].get(value, set())
                from itertools import islice
                print(f"dict[{field}] -> set of ISBNs | {len(ids)} matches (up to 20 shown)")
                pprint({value: set(islice(ids, 20))})
            elif choice == "5":
                book = library.get_book(input("Enter ISBN: "))
                from collections import deque
                from itertools import islice
                queue = library.waitlists.get(book.isbn, deque())
                print(f"deque size: {len(queue)} (first 20 shown)")
                pprint({book.isbn: deque(islice(queue, 20))})
                print("Membership set (up to 20):")
                pprint({book.isbn: set(islice(library.waitlist_members.get(book.isbn, set()), 20))})
            elif choice == "6":
                m = library.get_member(input("Enter Member ID: "))
                from itertools import islice
                loans = library.member_loans.get(m.member_id, set())
                waiting = library.member_waitlists.get(m.member_id, set())
                print(f"Member loan index ({len(loans)} IDs; up to 20):")
                pprint({m.member_id: set(islice(loans, 20))})
                print(f"Member waitlist index ({len(waiting)} ISBNs; up to 20):")
                pprint({m.member_id: set(islice(waiting, 20))})
            elif choice == "7":
                records = list(library.books.values())
                ordered = merge_sort(records, lambda book: book.isbn)
                print("List of Book references (first 10 ISBNs):")
                pprint([book.isbn for book in records[:10]])
                print("Sorted list for binary search (first 10 ISBNs):")
                pprint([book.isbn for book in ordered[:10]])
                print(f"Each list contains {len(records):,} references, not duplicated Book objects.")
            else:
                print("Invalid choice.")
        except ValueError as error:
            print(f"Error: {error}")


def sort_books(library):
    heading("SORT BOOKS")
    fields = {"1": "title", "2": "author", "3": "isbn", "4": "availability", "5": "popularity"}
    print("1. Title (A–Z)\n2. Author (A–Z)\n3. ISBN\n4. Available quantity (highest first)\n5. Times borrowed (highest first)\n0. Back")
    choice = input("Enter choice: ").strip()
    if choice == "0":
        return
    if choice not in fields:
        raise ValueError("Invalid sorting option.")
    records, ns = timed(lambda: library.sorted_books(fields[choice]))
    print("Algorithm: Merge Sort | O(N log N) time | O(N) extra space")
    show_time("Sorting time", ns)
    view_books(records, f"SORTED BY {fields[choice].upper()}")


def generate_books(library):
    heading("GENERATE RANDOM BOOKS")
    print("Adds real records to this session's catalogue; original CSV remains untouched.")
    count = int(input("Enter Number of Additional Books (1–100000): "))
    minimum = int(input("Enter Minimum Copies per Book: "))
    maximum = int(input("Enter Maximum Copies per Book: "))
    added, ns = timed(lambda: library.generate_books(count, minimum, maximum))
    print(f"Generated {added:,} books. Catalogue now has {len(library.books):,} unique ISBNs.")
    show_time("Generate and index records", ns)


# ---------------- BENCHMARK MENUS ----------------

class PerformanceMenu:
    """Store benchmark results only for this session; separate from library data."""

    def __init__(self, library):
        self.library = library
        self.history = []  # One row per experiment/input; keeps repeated sizes.

    def export(self):
        if not self.history:
            print("No benchmark results to export yet.")
            return
        folder = ROOT / "performance_results"
        folder.mkdir(exist_ok=True)
        path = folder / f"benchmark_{datetime.now():%Y-%m-%d_%H%M%S_%f}.csv"
        # A long-form CSV works with Excel and makes plotting by N straightforward.
        with path.open("x", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(("experiment", "input_size", "source", "metric", "value", "unit"))
            for experiment, n, source, metrics in self.history:
                for name, value in metrics.items():
                    unit = "records" if name.endswith("matches") else "ns"
                    writer.writerow((experiment, n, source, name, value, unit))
        print(f"Performance results exported to: {path}")

    def show_history(self, experiment):
        # Separate tables keep the wider search results readable in a terminal.
        groups = {
            "Loading": [("List", "Dictionary", "Deque")],
            "Searching": [("Last linear", "Last binary", "Last dict"),
                          ("Missing linear", "Missing binary", "Missing dict"),
                          ("Genre linear", "Genre indexed", "Genre matches"),
                          ("Multi linear", "Multi indexed", "Multi matches"), ("Sort prep",)],
            "Waitlist": [("List remove", "Deque remove", "List append", "Deque append")],
            "Sorting": [("Merge sort ranking",)],
        }
        history = [(n, source, m) for exp, n, source, m in self.history if exp == experiment]
        if not history:
            return
        print("\nMedian of 7 runs, per operation in microseconds (µs); match counts are records.")
        for keys in groups[experiment]:
            rows = [(f"{n:,}", source, *[f"{m[k]:,}" if k.endswith("matches") else f"{m[k]/1000:.3f}" for k in keys])
                    for n, source, m in history]
            print()
            print_table(("N", "Source", *keys), rows, (9, 10, *[max(14, len(k)) for k in keys]))
        if experiment == "Searching":
            print("Sort prep = one measured Merge Sort of the ISBN list; excluded from lookup medians.")
        print("Input sizes may be repeated; previous measurements remain visible.")

    def run(self, experiment):
        functions = {"Loading": lambda n: loading_benchmark(sample_books(n)),
                     "Searching": search_benchmark, "Waitlist": waitlist_benchmark,
                     "Sorting": sorting_benchmark}
        if experiment == "Loading":
            heading("ACTUAL STARTUP LOADING TIMES")
            for label, ns in self.library.load_metrics.items():
                show_time(label, ns)
            print("Construction comparison below excludes CSV reading and record generation.")
        while True:
            heading(f"{experiment.upper()} PERFORMANCE")
            self.show_history(experiment)
            print("Enter a synthetic input size (e.g. 100, 1000, 10000, 100000).")
            if experiment == "Loading":
                print("C. Compare structures using the current catalogue")
            if experiment == "Searching":
                print("C. Compare a chosen ISBN in the current catalogue")
            print("S. Export collected benchmark results | 0. Back")
            choice = input("Enter size or option: ").strip().lower()
            try:
                if choice == "0":
                    return
                if choice == "s":
                    self.export()
                    continue
                if choice == "c" and experiment == "Loading":
                    records = list(self.library.books.values())
                    n, source, metrics = len(records), "Live", loading_benchmark(records)
                elif choice == "c" and experiment == "Searching":
                    records = list(self.library.books.values())
                    target = input("Enter ISBN to compare: ")
                    metrics, book = isbn_benchmark(records, target)
                    print(f"Catalogue size: {len(records):,} | All three methods agree: {book.title if book else 'Not found'}")
                    for label, ns in metrics.items():
                        show_time(label, ns)
                    print("Sorted-list preparation is excluded from lookup timings.")
                    self.history.append(("Live ISBN", len(records), target, metrics))
                    continue
                else:
                    n = int(choice)
                    source, metrics = "Synthetic", functions[experiment](n)
                self.history.append((experiment, n, source, metrics))
            except (ValueError, OSError) as error:
                print(f"Error: {error}")


def startup(as_of=None):
    heading("NCL-COLL LIBRARY SYSTEM")
    print("1. Load original CSV data (default)\n2. Load previously exported session\n0. Exit")
    choice = input("Select data source: ").strip()
    if choice == "0":
        return None
    folder = ROOT
    if choice == "2":
        export_root = ROOT / "exports"
        folders = sorted((p for p in export_root.iterdir() if p.is_dir() and not p.name.startswith(".")
                          and all((p / f"{name}.csv").is_file() for name in CSVStorage.SCHEMAS)), reverse=True) if export_root.is_dir() else []
        if not folders:
            print("No complete exports found. Loading original data instead.")
        else:
            for number, path in enumerate(folders, 1):
                print(f"{number}. {path.name}")
            index = int(input("Select saved session number (0 = original): "))
            if index:
                if not 1 <= index <= len(folders):
                    raise ValueError("Invalid saved session number.")
                folder = folders[index - 1]
    elif choice not in ("", "1"):
        raise ValueError("Invalid startup choice.")
    library = CSVStorage.load(folder, as_of)
    print(f"\nLoaded {len(library.books):,} books, {len(library.members):,} members, {len(library.loans):,} loans and {len(library.waitlist_dates):,} waiting requests.")
    print(f"Source: {folder}\nOriginal CSVs are read-only during operation.")
    print(f"Library date: {date_text(library.today)} | Loan period: {LOAN_PERIOD_DAYS} days | Fine: {money(DAILY_FINE_PENCE)}/day")
    if as_of:
        print("Fixed demonstration date enabled (normal startup uses the current system date).")
    for label, ns in library.load_metrics.items():
        show_time(label, ns)
    return library


def exit_library(library):
    if not library.data_changed:
        print("No unsaved library changes. Goodbye!")
        return True
    print("\nUnsaved changes detected. Original CSV files remain untouched.")
    print("1. Export library data to a new CSV folder and exit\n2. Discard changes and exit\n3. Cancel and return to menu")
    choice = input("Enter choice: ").strip()
    if choice == "1":
        try:
            folder, ns = timed(lambda: CSVStorage.export(library, ROOT / "exports"))
            print(f"Export completed: {folder}\nFour CSV files saved. Original files unchanged.")
            show_time("Export time (separate from in-memory operations)", ns)
            print("Goodbye!")
            return True
        except (OSError, ValueError) as error:
            print(f"Export failed: {error}. Your in-memory changes have been retained.")
            return False
    if choice == "2":
        print("Session changes discarded. Goodbye!")
        return True
    if choice != "3":
        print("Invalid choice; returning to the main menu.")
    return False


def main():
    parser = argparse.ArgumentParser(description="NCL-Coll Library in-memory prototype")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Optional fixed demo date (YYYY-MM-DD); default is today's date.")
    args = parser.parse_args()
    try:
        library = startup(args.as_of)
    except (OSError, ValueError) as error:
        print(f"Unable to load library: {error}")
        return 1
    if library is None:
        return 0
    performance = PerformanceMenu(library)
    actions = {
        "1": lambda: view_books(library.books.values()), "2": lambda: view_members(library),
        "3": lambda: search_books(library), "4": lambda: add_book(library), "5": lambda: add_copies(library),
        "6": lambda: borrow_book(library), "7": lambda: return_book(library), "8": lambda: view_loans(library),
        "9": lambda: view_waitlists(library), "10": lambda: most_borrowed(library),
        "11": lambda: inspect_structures(library), "12": lambda: sort_books(library),
        "13": lambda: generate_books(library), "14": lambda: performance.run("Loading"),
        "15": lambda: performance.run("Searching"), "16": lambda: performance.run("Waitlist"),
        "17": lambda: performance.run("Sorting"),
    }
    while True:
        heading("NCL-COLL LIBRARY SYSTEM")
        overdue = sum(library.loans[loan_id].days_late(library.today) > 0 for loan_id in library.active_loans)
        print(f"Books: {len(library.books):,} | Members: {len(library.members):,} | Date: {date_text(library.today)}")
        print(f"Active loans: {len(library.active_loans):,} | Inactive: {len(library.inactive_loans):,} | Overdue: {overdue:,}")
        print(f"Waiting requests: {len(library.waitlist_dates):,} | Unsaved changes: {'Yes' if library.data_changed else 'No'}")
        print("\nLIBRARY MANAGEMENT\n 1. View Books\n 2. View Members\n 3. Search Books\n 4. Add New Book\n 5. Add Copies\n 6. Borrow Book\n 7. Return Book\n 8. View Loans\n 9. View Waitlists\n10. View Most Borrowed Books")
        print("\nDATA STRUCTURES AND ALGORITHMS\n11. View Data Structures\n12. Sort Books\n13. Generate Random Books")
        print("\nPERFORMANCE EVALUATION\n14. Data Loading Performance\n15. Searching Performance\n16. Waitlist Performance\n17. Sorting Performance\n\n 0. Exit Application")
        choice = input("\nEnter choice: ").strip()
        if choice == "0":
            if exit_library(library):
                return 0
        elif choice in actions:
            try:
                actions[choice]()
            except (ValueError, OSError) as error:
                print(f"Error: {error}")
        else:
            print("Invalid choice. Enter a number from 0 to 17.")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nApplication interrupted. Unsaved in-memory changes were not exported. Use menu 0 for a controlled exit.")
        raise SystemExit(1)
