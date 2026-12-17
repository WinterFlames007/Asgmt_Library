"""NCL-Coll Library: records, in-memory data structures, algorithms and CSV storage.

The Library class never opens a file. CSVStorage is the only class that reads
or exports library records. All operations between startup and exit use RAM.
"""

import csv
import random
import shutil
import tempfile
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median
from time import perf_counter_ns

LOAN_PERIOD_DAYS = 14
DAILY_FINE_PENCE = 50  # Integer pence avoids floating-point currency errors.
MAX_BENCHMARK_SIZE = 100_000
FIELDS = ("title", "author", "genre", "availability")


def isbn13(number):
    """Make a 13-digit identifier with a valid ISBN-13 check digit."""
    prefix = str(number)
    check = (-sum(int(digit) * (1 if i % 2 == 0 else 3)
                  for i, digit in enumerate(prefix))) % 10
    return prefix + str(check)


def clean_isbn(value):
    value = str(value).replace("-", "").replace(" ", "").strip()
    if len(value) != 13 or not value.isascii() or not value.isdigit():
        raise ValueError("Enter a 13-digit ISBN.")
    return value


def normalise(value):
    """Case-insensitive exact matching for text fields."""
    return str(value).strip().casefold()


def money(pence):
    return f"£{Decimal(pence) / 100:.2f}"


def parse_money(value):
    try:
        amount = Decimal(value) * 100
        if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
            raise ValueError
        return int(amount)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Fines must be a non-negative amount with at most two decimal places.") from None


@dataclass
class Book:
    isbn: str
    title: str
    author: str
    genre: str
    total_copies: int
    available_copies: int = 0
    times_borrowed: int = 0

    @property
    def availability(self):
        # Availability is derived, not stored as a second independent flag.
        return "available" if self.available_copies > 0 else "unavailable"


@dataclass
class Member:
    member_id: str
    name: str
    fines_pence: int = 0  # Outstanding fines from completed loans only.


@dataclass
class Loan:
    loan_id: str
    member_id: str
    isbn: str
    borrowed_date: date
    due_date: date
    return_date: date | None = None

    @property
    def status(self):
        return "Active" if self.return_date is None else "Inactive"

    def days_late(self, today):
        end_date = self.return_date or today
        return max(0, (end_date - self.due_date).days)

    def fine(self, today):
        return self.days_late(today) * DAILY_FINE_PENCE


# ---------------- SEARCHING AND SORTING ALGORITHMS ----------------

def linear_search(records, isbn):
    """Scan a list one record at a time: O(N) worst-case, O(1) extra space."""
    for book in records:
        if book.isbn == isbn:
            return book
    return None


def binary_search(records, isbn):
    """Search a list already sorted by ISBN: O(log N), O(1) extra space."""
    low, high = 0, len(records) - 1
    while low <= high:
        middle = (low + high) // 2
        if records[middle].isbn == isbn:
            return records[middle]
        if records[middle].isbn < isbn:
            low = middle + 1
        else:
            high = middle - 1
    return None


def merge_sort(records, key):
    """Stable divide-and-conquer sort: O(N log N) time, O(N) extra space.

    Split the input, recursively sort each half, then merge the two halves.
    A reusable key function lets us sort books, loans or other records.
    The original collection is not modified.
    """
    if len(records) <= 1:
        return list(records)
    middle = len(records) // 2
    left = merge_sort(records[:middle], key)
    right = merge_sort(records[middle:], key)
    result = []
    i = j = 0
    while i < len(left) and j < len(right):
        # <= preserves the input order when two keys are equal (stable sort).
        if key(left[i]) <= key(right[j]):
            result.append(left[i])
            i += 1
        else:
            result.append(right[j])
            j += 1
    result.extend(left[i:])
    result.extend(right[j:])
    return result


# ---------------- LIBRARY ADT AND ITS DATA STRUCTURES ----------------

class Library:
    """The Library ADT defines the operations; dictionaries, sets and deques
    provide the concrete implementation. The CLI calls these methods instead
    of editing the structures directly.
    """

    def __init__(self, as_of=None):
        self.as_of = as_of  # Optional fixed date for reproducible tests/demos.
        self.books = {}  # ISBN -> Book; average O(1) lookup.
        self.members = {}  # Member ID -> Member.
        self.loans = {}  # Loan ID -> Loan (including completed history).

        # Secondary inverted indexes: field value -> set of matching ISBNs.
        self.indexes = {field: {} for field in FIELDS}
        self.member_loans = {}  # Member ID -> set of loan IDs.
        self.book_loans = {}  # ISBN -> set of loan IDs.
        self.active_loans = set()
        self.inactive_loans = set()
        self.active_by_pair = {}  # (member ID, ISBN) -> active loan ID.

        # FIFO queues store member IDs, with sets for fast duplicate checking.
        self.waitlists = {}  # ISBN -> deque of member IDs.
        self.waitlist_members = {}  # ISBN -> set of waiting member IDs.
        self.member_waitlists = {}  # Member ID -> set of ISBNs.
        self.waitlist_dates = {}  # (ISBN, member ID) -> date joined.

        self.data_changed = False
        self.next_loan_number = 1
        self.next_generated_isbn = 978100000000
        self.load_metrics = {}

    @property
    def today(self):
        return self.as_of or date.today()

    @staticmethod
    def _index_add(index, key, value):
        index.setdefault(key, set()).add(value)

    @staticmethod
    def _index_remove(index, key, value):
        index[key].remove(value)
        if not index[key]:
            del index[key]

    def get_book(self, isbn):
        isbn = clean_isbn(isbn)
        if isbn not in self.books:
            raise ValueError("Book ISBN not found.")
        return self.books[isbn]

    def get_member(self, member_id):
        member_id = member_id.strip().upper()
        if member_id not in self.members:
            raise ValueError("Member ID not found.")
        return self.members[member_id]

    def add_book(self, isbn, title, author, genre, quantity):
        isbn = clean_isbn(isbn)
        title, author, genre = (str(value).strip() for value in (title, author, genre))
        if isbn in self.books:
            raise ValueError("ISBN already exists. Use Add Copies instead.")
        if not all((title, author, genre)):
            raise ValueError("Title, author and genre must not be empty.")
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Quantity must be a positive whole number.")
        book = Book(isbn, title, author, genre, quantity, quantity)
        self.books[isbn] = book
        for field in FIELDS:
            self._index_add(self.indexes[field], normalise(getattr(book, field)), isbn)
        self.data_changed = True
        return book

    def add_member(self, member_id, name, fines_pence=0):
        member_id, name = member_id.strip().upper(), name.strip()
        if not member_id or not name or member_id in self.members:
            raise ValueError("Member ID/name missing or member ID already exists.")
        if type(fines_pence) is not int or fines_pence < 0:
            raise ValueError("Invalid outstanding fine.")
        self.members[member_id] = Member(member_id, name, fines_pence)
        self.data_changed = True

    def _change_stock(self, book, available_delta, total_delta=0):
        """Keep the availability index synchronised when stock crosses zero."""
        old_status = book.availability
        new_total = book.total_copies + total_delta
        new_available = book.available_copies + available_delta
        if not 0 <= new_available <= new_total:
            raise ValueError("Stock would become inconsistent.")
        book.total_copies, book.available_copies = new_total, new_available
        if old_status != book.availability:
            self._index_remove(self.indexes["availability"], old_status, book.isbn)
            self._index_add(self.indexes["availability"], book.availability, book.isbn)

    def _filters(self, filters):
        if not filters:
            raise ValueError("Enter at least one search parameter.")
        cleaned = {}
        for field, value in filters.items():
            if field not in (*FIELDS, "isbn"):
                raise ValueError("Unknown search field.")
            value = clean_isbn(value) if field == "isbn" else normalise(value)
            if not value:
                raise ValueError("Search value must not be empty.")
            if field == "availability" and value not in ("available", "unavailable"):
                raise ValueError("Availability must be Available or Unavailable.")
            cleaned[field] = value
        return cleaned

    def search(self, filters):
        """Exact indexed search: average O(1 + R) for a single field.

        Multiple filters use set intersection, starting with the smallest
        set. No CSV reads, no catalogue scan and no mutation of the indexes.
        """
        filters = self._filters(filters)
        matches = []
        for field, value in filters.items():
            if field == "isbn":
                matches.append({value} if value in self.books else set())
            else:
                matches.append(self.indexes[field].get(value, set()))
        # A single-field search can use its set directly without copying it.
        matches.sort(key=len)
        ids = matches[0]
        for group in matches[1:]:
            ids = ids.intersection(group)
            if not ids:
                break
        return [self.books[isbn] for isbn in ids]

    def linear_filter(self, filters, records=None):
        """Baseline for a fair comparison: same filters and matching results."""
        filters = self._filters(filters)
        if records is None:
            records = self.books.values()
        return [book for book in records if all(
            normalise(getattr(book, field)) == value for field, value in filters.items())]

    def _register_loan(self, loan):
        """Register a historical or new loan and update its indexes/counter.

        Called only after validating the record. Initial history contributes
        to borrowing counts, but only ACTIVE loans reduce available stock.
        """
        book = self.get_book(loan.isbn)
        self.get_member(loan.member_id)
        if loan.loan_id in self.loans:
            raise ValueError("Duplicate loan ID.")
        if loan.due_date < loan.borrowed_date or (loan.return_date is not None
                and loan.return_date < loan.borrowed_date):
            raise ValueError("Loan dates are inconsistent.")
        pair = (loan.member_id, loan.isbn)
        if loan.return_date is None:
            if pair in self.active_by_pair:
                raise ValueError("Member already has an active loan for this book.")
            if book.available_copies == 0:
                raise ValueError("Active loans exceed available stock.")
            self._change_stock(book, -1)
            self.active_loans.add(loan.loan_id)
            self.active_by_pair[pair] = loan.loan_id
        else:
            self.inactive_loans.add(loan.loan_id)
        self.loans[loan.loan_id] = loan
        self._index_add(self.member_loans, loan.member_id, loan.loan_id)
        self._index_add(self.book_loans, loan.isbn, loan.loan_id)
        book.times_borrowed += 1
        # Update the next ID during loading; generating new IDs stays O(1).
        if loan.loan_id.startswith("L") and loan.loan_id[1:].isdigit():
            self.next_loan_number = max(self.next_loan_number, int(loan.loan_id[1:]) + 1)
        self.data_changed = True

    def _new_loan(self, book, member):
        today = self.today
        loan = Loan(f"L{self.next_loan_number:04d}", member.member_id, book.isbn,
                    today, today + timedelta(days=LOAN_PERIOD_DAYS))
        self._register_loan(loan)
        return loan

    def _enqueue(self, book, member, joined):
        """Enqueue at the rear in O(1); duplicate check uses a set."""
        isbn, member_id = book.isbn, member.member_id
        if book.available_copies > 0:
            raise ValueError("Book is available; borrow it instead of joining the waitlist.")
        if (member_id, isbn) in self.active_by_pair:
            raise ValueError("Member already has an active loan for this book.")
        if member_id in self.waitlist_members.get(isbn, set()):
            raise ValueError("Member is already waiting for this book.")
        self.waitlists.setdefault(isbn, deque()).append(member_id)
        self._index_add(self.waitlist_members, isbn, member_id)
        self._index_add(self.member_waitlists, member_id, isbn)
        self.waitlist_dates[(isbn, member_id)] = joined
        self.data_changed = True
        return len(self.waitlists[isbn])

    def borrow(self, member_id, isbn):
        """Borrow an available copy or automatically join its FIFO waitlist.

        Average O(1) for the operation, assuming normal dictionary/set hashing
        and bounded record sizes. Returns ('loan', Loan) or ('waitlist', position).
        """
        member, book = self.get_member(member_id), self.get_book(isbn)
        if (member.member_id, book.isbn) in self.active_by_pair:
            raise ValueError("Member already has an active loan for this book.")
        if book.available_copies == 0:
            return "waitlist", self._enqueue(book, member, self.today)
        return "loan", self._new_loan(book, member)

    def _serve_waitlist(self, book):
        """Use popleft() to allocate copies in FIFO order.

        Each allocation is O(1) on average; K allocations cost O(K).
        Fulfilled requests are removed entirely, not kept as waiting history.
        """
        allocated = []
        isbn = book.isbn
        while book.available_copies > 0 and self.waitlists.get(isbn):
            member_id = self.waitlists[isbn].popleft()
            self._index_remove(self.waitlist_members, isbn, member_id)
            self._index_remove(self.member_waitlists, member_id, isbn)
            del self.waitlist_dates[(isbn, member_id)]
            if not self.waitlists[isbn]:
                del self.waitlists[isbn]
            allocated.append(self._new_loan(book, self.members[member_id]))
        return allocated

    def add_copies(self, isbn, quantity):
        book = self.get_book(isbn)
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Additional quantity must be a positive whole number.")
        self._change_stock(book, quantity, quantity)
        self.data_changed = True
        return self._serve_waitlist(book)

    def return_book(self, member_id, isbn):
        """Close an active loan, charge any late fine ONCE, then serve FIFO."""
        member, book = self.get_member(member_id), self.get_book(isbn)
        pair = (member.member_id, book.isbn)
        loan_id = self.active_by_pair.get(pair)
        if loan_id is None:
            raise ValueError("This member has no active loan for this book.")
        loan = self.loans[loan_id]
        if self.today < loan.borrowed_date:
            raise ValueError("Today's date is before the loan's borrowed date.")
        loan.return_date = self.today
        fine = loan.fine(self.today)
        member.fines_pence += fine
        self.active_loans.remove(loan_id)
        self.inactive_loans.add(loan_id)
        del self.active_by_pair[pair]
        self._change_stock(book, 1)
        self.data_changed = True
        return loan, fine, self._serve_waitlist(book)

    def loans_for(self, status="all", member_id=None, isbn=None):
        """Retrieve IDs from indexes, then merge sort newest borrowed date first."""
        if status not in ("all", "active", "inactive", "overdue"):
            raise ValueError("Unknown loan status.")
        groups = []
        if member_id is not None:
            groups.append(self.member_loans.get(self.get_member(member_id).member_id, set()))
        if isbn is not None:
            groups.append(self.book_loans.get(self.get_book(isbn).isbn, set()))
        if status in ("active", "overdue"):
            groups.append(self.active_loans)
        elif status == "inactive":
            groups.append(self.inactive_loans)
        if groups:
            groups.sort(key=len)
            ids = groups[0]
            for group in groups[1:]:
                ids = ids.intersection(group)
            records = [self.loans[loan_id] for loan_id in ids]
        else:
            records = list(self.loans.values())
        if status == "overdue":
            records = [loan for loan in records if loan.days_late(self.today) > 0]
        # Negative ordinal sorts descending; Loan ID is a deterministic tie-breaker.
        return merge_sort(records, lambda loan: (-loan.borrowed_date.toordinal(), loan.loan_id))

    def member_summary(self, member_id):
        member = self.get_member(member_id)
        ids = self.member_loans.get(member.member_id, set())
        active = ids.intersection(self.active_loans)
        accrued = sum(self.loans[loan_id].fine(self.today) for loan_id in active)
        return member, len(active), len(ids) - len(active), accrued

    def waitlist_for_book(self, isbn):
        book = self.get_book(isbn)
        # Positions are derived from deque order, not stored as mutable counters.
        return [(position, member_id, self.waitlist_dates[(book.isbn, member_id)])
                for position, member_id in enumerate(self.waitlists.get(book.isbn, ()), 1)]

    def waitlists_for_member(self, member_id):
        member = self.get_member(member_id)
        result = []
        # The reverse index finds relevant books without scanning unrelated queues.
        # deque.index is O(W), which is the cost of finding a CURRENT position.
        for isbn in sorted(self.member_waitlists.get(member.member_id, set())):
            queue = self.waitlists[isbn]
            result.append((isbn, queue.index(member.member_id) + 1, len(queue),
                           self.waitlist_dates[(isbn, member.member_id)]))
        return result

    def sorted_books(self, field):
        keys = {
            "title": lambda b: (normalise(b.title), b.isbn),
            "author": lambda b: (normalise(b.author), b.isbn),
            "isbn": lambda b: b.isbn,
            "availability": lambda b: (-b.available_copies, b.isbn),
            "popularity": lambda b: (-b.times_borrowed, b.isbn),
        }
        if field not in keys:
            raise ValueError("Unknown sorting field.")
        return merge_sort(list(self.books.values()), keys[field])

    def generate_books(self, count, min_copies, max_copies):
        """Generate unique books in the LIVE catalogue, updating every index."""
        if (any(type(n) is not int for n in (count, min_copies, max_copies))
                or not 1 <= count <= MAX_BENCHMARK_SIZE or not 1 <= min_copies <= max_copies):
            raise ValueError("Invalid record count or copy range.")
        genres = ("Computing", "Business", "Engineering", "Science", "History", "Literature")
        topics = ("Foundations", "Practical Guide", "Principles", "Advanced Studies", "Handbook")
        for _ in range(count):
            while True:
                isbn = isbn13(self.next_generated_isbn)
                self.next_generated_isbn += 1
                if isbn not in self.books:
                    break
            genre = random.choice(genres)
            title = f"{random.choice(topics)} of {genre} {isbn[-7:-1]}"
            author = random.choice(("Alex Morgan", "Sam Taylor", "Jordan Wilson", "Casey Brown"))
            self.add_book(isbn, title, author, genre, random.randint(min_copies, max_copies))
        return count

    def validate(self):
        """Reconstruct indexes/counters to verify consistency (used in tests/load).

        This is deliberately NOT called on every loan, which would add a full
        catalogue/history scan to an otherwise efficient operation.
        """
        indexes = {field: {} for field in FIELDS}
        member_loans, book_loans, pairs = {}, {}, {}
        active, inactive = set(), set()
        counts, used = {}, {}
        for loan_id, loan in self.loans.items():
            if loan_id != loan.loan_id or loan.isbn not in self.books or loan.member_id not in self.members:
                raise ValueError("Invalid loan reference.")
            self._index_add(member_loans, loan.member_id, loan_id)
            self._index_add(book_loans, loan.isbn, loan_id)
            counts[loan.isbn] = counts.get(loan.isbn, 0) + 1
            if loan.return_date is None:
                pair = (loan.member_id, loan.isbn)
                if pair in pairs:
                    raise ValueError("Duplicate active loan.")
                pairs[pair] = loan_id
                active.add(loan_id)
                used[loan.isbn] = used.get(loan.isbn, 0) + 1
            else:
                inactive.add(loan_id)
        if (member_loans != self.member_loans or book_loans != self.book_loans
                or active != self.active_loans or inactive != self.inactive_loans or pairs != self.active_by_pair):
            raise ValueError("Loan indexes are inconsistent.")
        for isbn, book in self.books.items():
            if (not 0 <= book.available_copies <= book.total_copies
                    or book.total_copies - used.get(isbn, 0) != book.available_copies
                    or counts.get(isbn, 0) != book.times_borrowed):
                raise ValueError("Stock or borrowing counter is inconsistent.")
            for field in FIELDS:
                self._index_add(indexes[field], normalise(getattr(book, field)), isbn)
        if indexes != self.indexes:
            raise ValueError("Book search indexes are inconsistent.")
        reverse, members, waiting_pairs = {}, {}, set()
        for isbn, queue in self.waitlists.items():
            if not queue or self.books[isbn].available_copies != 0 or len(queue) != len(set(queue)):
                raise ValueError("Invalid waiting queue.")
            members[isbn] = set(queue)
            for member_id in queue:
                if member_id not in self.members or (member_id, isbn) in pairs:
                    raise ValueError("Invalid waiting member.")
                self._index_add(reverse, member_id, isbn)
                waiting_pairs.add((isbn, member_id))
        if (members != self.waitlist_members or reverse != self.member_waitlists
                or waiting_pairs != set(self.waitlist_dates)):
            raise ValueError("Waitlist indexes are inconsistent.")
        return True


# ---------------- CSV STORAGE: STARTUP AND OPTIONAL EXIT EXPORT ----------------

class CSVStorage:
    """Read four source CSVs and export new copies. Never overwrite input files."""

    SCHEMAS = {
        "books": ("isbn", "title", "author", "genre", "total_copies"),
        "members": ("member_id", "name", "outstanding_fines"),
        "loans": ("loan_id", "member_id", "isbn", "borrowed_date", "due_date", "return_date", "status"),
        "waitlists": ("isbn", "member_id", "position", "date_joined"),
    }

    @classmethod
    def _read(cls, folder, name):
        path = folder / f"{name}.csv"
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if not set(cls.SCHEMAS[name]).issubset(reader.fieldnames or ()):
                raise ValueError(f"{path.name}: missing required CSV columns.")
            rows = []
            for line, row in enumerate(reader, 2):
                if None in row or any(row.get(field) is None for field in cls.SCHEMAS[name]):
                    raise ValueError(f"{path.name} line {line}: malformed row.")
                rows.append({field: row[field].strip() for field in cls.SCHEMAS[name]})
            return rows

    @classmethod
    def load(cls, folder, as_of=None):
        folder = Path(folder)
        start = perf_counter_ns()
        rows = {name: cls._read(folder, name) for name in cls.SCHEMAS}
        read_ns = perf_counter_ns() - start
        build_start = perf_counter_ns()
        library = Library(as_of)
        # Order matters: books/members must exist before loans and waitlists.
        for name in ("books", "members", "loans", "waitlists"):
            try:
                if name == "books":
                    for row in rows[name]:
                        library.add_book(row["isbn"], row["title"], row["author"], row["genre"], int(row["total_copies"]))
                elif name == "members":
                    for row in rows[name]:
                        library.add_member(row["member_id"], row["name"], parse_money(row["outstanding_fines"]))
                elif name == "loans":
                    for row in rows[name]:
                        loan = Loan(row["loan_id"], row["member_id"].upper(), clean_isbn(row["isbn"]),
                                    date.fromisoformat(row["borrowed_date"]), date.fromisoformat(row["due_date"]),
                                    date.fromisoformat(row["return_date"]) if row["return_date"] else None)
                        if not loan.loan_id or normalise(row["status"]) != normalise(loan.status):
                            raise ValueError("Loan ID missing or status does not match return date.")
                        library._register_loan(loan)
                else:
                    # Position is stored in the CSV to preserve FIFO on reload.
                    # Rebuild deques in that order, even if rows were rearranged.
                    ordered = sorted(rows[name], key=lambda row: (row["isbn"], int(row["position"])))
                    for row in ordered:
                        book = library.get_book(row["isbn"])
                        member = library.get_member(row["member_id"])
                        if int(row["position"]) != len(library.waitlists.get(book.isbn, ())) + 1:
                            raise ValueError("Waitlist positions must be consecutive starting at 1.")
                        library._enqueue(book, member, date.fromisoformat(row["date_joined"]))
            except (ValueError, KeyError) as error:
                raise ValueError(f"{name}.csv: {error}") from None
        build_ns = perf_counter_ns() - build_start
        check_start = perf_counter_ns()
        library.validate()
        library.load_metrics = {"CSV read / row parsing": read_ns,
                                "Build records and data structures": build_ns,
                                "Consistency validation": perf_counter_ns() - check_start,
                                "Total load": perf_counter_ns() - start}
        library.data_changed = False  # Loading the initial records is not an edit.
        return library

    @classmethod
    def _write(cls, folder, name, rows):
        with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(cls.SCHEMAS[name])
            writer.writerows(rows)

    @classmethod
    def export(cls, library, export_root):
        """Write a complete session to a NEW timestamped folder.

        Stage files first; publish the folder only after all writes succeed.
        This avoids presenting a partially saved session as a complete export.
        """
        library.validate()
        export_root = Path(export_root)
        export_root.mkdir(parents=True, exist_ok=True)
        folder = export_root / datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
        staging = Path(tempfile.mkdtemp(prefix=".pending_", dir=export_root))
        try:
            cls._write(staging, "books", ((b.isbn, b.title, b.author, b.genre, b.total_copies)
                                          for b in library.books.values()))
            cls._write(staging, "members", ((m.member_id, m.name, f"{Decimal(m.fines_pence) / 100:.2f}")
                                            for m in library.members.values()))
            cls._write(staging, "loans", ((l.loan_id, l.member_id, l.isbn, l.borrowed_date, l.due_date,
                                           l.return_date or "", l.status) for l in library.loans_for()))
            cls._write(staging, "waitlists", ((isbn, member_id, position, library.waitlist_dates[(isbn, member_id)])
                                               for isbn, queue in library.waitlists.items()
                                               for position, member_id in enumerate(queue, 1)))
            staging.rename(folder)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        library.data_changed = False
        return folder


# ---------------- PERFORMANCE EVALUATION (ISOLATED FROM LIVE DATA) ----------------

def timed(operation):
    """Return the result and elapsed nanoseconds, excluding printing/input."""
    start = perf_counter_ns()
    result = operation()
    return result, perf_counter_ns() - start


def median_time(operation, repeats=1, runs=7):
    """Median nanoseconds per operation, using repeated calls for tiny lookups."""
    samples = []
    for _ in range(runs):
        start = perf_counter_ns()
        for _ in range(repeats):
            operation()
        samples.append((perf_counter_ns() - start) / repeats)
    return median(samples)


def check_size(n):
    if type(n) is not int or not 1 <= n <= MAX_BENCHMARK_SIZE:
        raise ValueError(f"Enter a size from 1 to {MAX_BENCHMARK_SIZE:,}.")


def sample_books(n):
    """Deterministic synthetic records for benchmarking; not live library data."""
    check_size(n)
    rng = random.Random(607)
    return [Book(isbn13(978200000000 + i), f"Study Book {i + 1}", f"Author {i % 20}",
                 "Computing" if i % 5 == 0 else "Science", 5, 0 if i % 3 == 0 else 5,
                 rng.randrange(100)) for i in range(n)]


def loading_benchmark(records):
    """Compare construction from the SAME already-parsed Book objects.

    List/deque contain references; the dict additionally builds an ISBN hash
    index. CSV I/O, record generation and validation are excluded.
    """
    return {
        "List": median_time(lambda: list(records)),
        "Dictionary": median_time(lambda: {book.isbn: book for book in records}),
        "Deque": median_time(lambda: deque(records)),
    }


def isbn_benchmark(records, target):
    """Compare the same exact ISBN query; preparation is outside lookup timing."""
    target = clean_isbn(target)
    lookup = {book.isbn: book for book in records}
    ordered, preparation = timed(lambda: merge_sort(records, lambda book: book.isbn))
    results = [linear_search(records, target), binary_search(ordered, target), lookup.get(target)]
    if not results[0] == results[1] == results[2]:
        raise RuntimeError("Search methods returned different results.")
    loops = max(1, min(1000, 100_000 // max(1, len(records))))
    return {
        "Linear": median_time(lambda: linear_search(records, target), loops),
        "Binary": median_time(lambda: binary_search(ordered, target), 1000),
        "Dictionary": median_time(lambda: lookup.get(target), 1000),
        "Sort prep": preparation,
    }, results[0]


def search_benchmark(n):
    """Measure last/missing ISBN, genre and multi-field searches separately."""
    records = sample_books(n)
    # Build temporary indexes from identical records before timing.
    lab = Library()
    for book in records:
        lab.books[book.isbn] = book
        for field in FIELDS:
            lab._index_add(lab.indexes[field], normalise(getattr(book, field)), book.isbn)
    lookup = lab.books
    ordered, preparation = timed(lambda: merge_sort(records, lambda book: book.isbn))
    loops = max(1, min(1000, 100_000 // n))
    result = {}
    for label, target in (("Last", records[-1].isbn), ("Missing", "0000000000000")):
        if not linear_search(records, target) == binary_search(ordered, target) == lookup.get(target):
            raise RuntimeError("ISBN search results disagree.")
        result[f"{label} linear"] = median_time(lambda: linear_search(records, target), loops)
        result[f"{label} binary"] = median_time(lambda: binary_search(ordered, target), 1000)
        result[f"{label} dict"] = median_time(lambda: lookup.get(target), 1000)
    result["Sort prep"] = preparation
    for label, filters in (("Genre", {"genre": "Computing"}),
                           ("Multi", {"genre": "Computing", "availability": "available"})):
        linear = lab.linear_filter(filters, records)
        indexed = lab.search(filters)
        if {b.isbn for b in linear} != {b.isbn for b in indexed}:
            raise RuntimeError("Indexed and linear results disagree.")
        result[f"{label} linear"] = median_time(lambda: lab.linear_filter(filters, records), loops)
        result[f"{label} indexed"] = median_time(lambda: lab.search(filters), loops)
        result[f"{label} matches"] = len(indexed)
    return result


def waitlist_benchmark(n):
    """Measure front removal and append, not queue construction.

    Each of seven samples starts with N items. Time a short batch of removals
    (at most 10% of N and at most 100) so size stays close to N.
    """
    check_size(n)
    repeats = max(1, min(100, n // 10))
    results = {}
    for label, constructor in (("List", list), ("Deque", deque)):
        removes, appends = [], []
        for _ in range(7):
            queue = constructor(range(n))  # Setup excluded from timer.
            remove = (lambda: queue.pop(0)) if label == "List" else queue.popleft
            start = perf_counter_ns()
            for _ in range(repeats):
                remove()
            removes.append((perf_counter_ns() - start) / repeats)
            queue = constructor(range(n))
            start = perf_counter_ns()
            for i in range(repeats):
                queue.append(i)
            appends.append((perf_counter_ns() - start) / repeats)
        results[f"{label} remove"] = median(removes)
        results[f"{label} append"] = median(appends)
    return results


def sorting_benchmark(n):
    records = sample_books(n)
    key = lambda book: (-book.times_borrowed, book.isbn)
    if merge_sort(records, key) != sorted(records, key=key):
        raise RuntimeError("Merge sort verification failed.")
    return {"Merge sort ranking": median_time(lambda: merge_sort(records, key))}
