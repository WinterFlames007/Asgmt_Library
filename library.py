"""NCL-Coll Library: records, in-memory data structures, algorithms and CSV storage.

The Library class never opens a file. CSVStorage is the only class that reads
or exports library records. All operations between startup and exit use RAM.
"""

import csv
import random
import shutil
import tempfile
from collections import deque #Use a deque to manage waiting members in the order they joined.
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation # Use Decimal to handle money accurately when reading and displaying fines.
from pathlib import Path
from statistics import median	# Use the median to reduce the effect of unusually fast or slow measurements.
from time import perf_counter_ns

LOAN_PERIOD_DAYS = 14 # Set the borrowing period, daily fine and maximum benchmark size.
DAILY_FINE_PENCE = 50  # Integer pence avoids floating-point currency errors.
MAX_BENCHMARK_SIZE = 100_000
FIELDS = ("title", "author", "genre", "availability") # These are the four book fields that have their own search indexes.


# Generate a 13-digit ISBN by calculating and adding its check digit.
def isbn13(number):
    """Make a 13-digit identifier with a valid ISBN-13 check digit."""
    prefix = str(number)
    check = (-sum(int(digit) * (1 if i % 2 == 0 else 3) # Multiply alternate digits by 1 and 3 to work out the final check digit.
                  for i, digit in enumerate(prefix))) % 10
    return prefix + str(check)


# Remove unnecessary spaces and hyphens and check that the ISBN contains 13 digits.
def clean_isbn(value):
    value = str(value).replace("-", "").replace(" ", "").strip()
    if len(value) != 13 or not value.isascii() or not value.isdigit():
        raise ValueError("Enter a 13-digit ISBN.")
    return value

# Remove extra spaces and ignore letter case so matching text gives the same result.
def normalise(value):
    """Case-insensitive exact matching for text fields."""
    return str(value).strip().casefold()


# Convert the stored value in pence into pounds for display.
def money(pence):
    return f"£{Decimal(pence) / 100:.2f}"


# Convert money from the CSV into whole pence and reject invalid fine amounts.
def parse_money(value):
    try:
        amount = Decimal(value) * 100
        if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
            raise ValueError
        return int(amount)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Fines must be a non-negative amount with at most two decimal places.") from None

# Store the details of each book, including its stock and borrowing count.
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
        # Availability is derived, not stored as a second independent flag. this works out the availability from the number of copies rather than storing another separate value.
        return "available" if self.available_copies > 0 else "unavailable"

# Store each member's details and outstanding fines from completed loans.
@dataclass
class Member:
    member_id: str
    name: str
    fines_pence: int = 0  # Outstanding fines from completed loans only.



# Keep a record of who borrowed the book and when it was borrowed, due and returned.
@dataclass
class Loan:
    loan_id: str
    member_id: str
    isbn: str
    borrowed_date: date
    due_date: date
    return_date: date | None = None

    @property
    def status(self): # A loan remains active until a return date has been recorded.
        return "Active" if self.return_date is None else "Inactive"

    def days_late(self, today):
        end_date = self.return_date or today         # Use today's date for active loans or the actual return date for completed loans.
        return max(0, (end_date - self.due_date).days) # Return zero if the book is not overdue instead of returning a negative number.


# Multiply the overdue days by the daily fine of 50 pence.
    def fine(self, today):
        return self.days_late(today) * DAILY_FINE_PENCE


# ---------------- SEARCHING AND SORTING ALGORITHMS ----------------

def linear_search(records, isbn):
    """Scan a list one record at a time: O(N) worst-case, O(1) extra space."""
    # Check each book in order until the requested ISBN is found.
    for book in records:
        if book.isbn == isbn:
            return book
    return None # Return None if every record has been checked without finding a match.


def binary_search(records, isbn):
    """Search a list already sorted by ISBN: O(log N), O(1) extra space."""
    low, high = 0, len(records) - 1 # Start with the first and last positions of the sorted list.
    while low <= high:
        middle = (low + high) // 2 # Find the middle record within the current search range.
        if records[middle].isbn == isbn:
            return records[middle]
        if records[middle].isbn < isbn: # Ignore the half of the list that cannot contain the requested ISBN.
            low = middle + 1
        else:
            high = middle - 1
    return None # The search range is now empty, so the ISBN was not found.


def merge_sort(records, key):
    """Stable divide-and-conquer sort: O(N log N) time, O(N) extra space.

    Split the input, recursively sort each half, then merge the two halves.
    A reusable key function lets us sort books, loans or other records.
    The original collection is not modified.
    """
    if len(records) <= 1: # A collection with zero or one record is already sorted.
        return list(records)
    middle = len(records) // 2 # Find the middle of the collection so it can be divided into two halves.
    left = merge_sort(records[:middle], key)# Recursively sort both halves before combining them.
    right = merge_sort(records[middle:], key)
    result = []
    i = j = 0 # Keep track of the current position in each sorted half.
    while i < len(left) and j < len(right): # Compare the next record from each half and add the smaller one to the result.
        # <= preserves the input order when two keys are equal (stable sort).
        if key(left[i]) <= key(right[j]):
            result.append(left[i]) 	# Add any remaining records once one of the two halves has been exhausted.
            i += 1
        else:
            result.append(right[j])
            j += 1
    result.extend(left[i:])
    result.extend(right[j:])
    return result # Return the sorted collection without modifying the original records.


# ---------------- LIBRARY ADT AND ITS DATA STRUCTURES ----------------

class Library:
    """The Library ADT defines the operations; dictionaries, sets and deques
    provide the concrete implementation. The CLI calls these methods instead
    of editing the structures directly.
    """

    def __init__(self, as_of=None):
        self.as_of = as_of  # Optional fixed date for reproducible tests/demos.
        self.books = {}  # ISBN -> Book; average O(1) lookup. it  Store books, members and loans against unique IDs for quick access.
        self.members = {}  # Member ID -> Member.
        self.loans = {}  # Loan ID -> Loan (including completed history).

        # Secondary inverted indexes: field value -> set of matching ISBNs.
        self.indexes = {field: {} for field in FIELDS} #Keep extra search indexes so we do not have to scan the whole catalogue.
        self.member_loans = {}  # Member ID -> set of loan IDs. this keep track of loans belonging to each member and book.
        self.book_loans = {}  # ISBN -> set of loan IDs.
        self.active_loans = set() # Separate active and completed loan IDs for easier filtering.
        self.inactive_loans = set()
        self.active_by_pair = {}  # (member ID, ISBN) -> active loan ID. Find a member's active loan for a particular book without searching the loan history.

        # FIFO queues store member IDs, with sets for fast duplicate checking.
        self.waitlists = {}  # ISBN -> deque of member IDs. this keeps a separate FIFO queue for every book that members are waiting for.
        self.waitlist_members = {}  # ISBN -> set of waiting member IDs. it uses sets to quickly check whether a member is already waiting for the book.
        self.member_waitlists = {}  # Member ID -> set of ISBNs.This is for keeping track of the different books each member is waiting for.
        self.waitlist_dates = {}  # (ISBN, member ID) -> date joined.

        self.data_changed = False # Track whether any library records have changed since loading or exporting.
        self.next_loan_number = 1 	# Keep track of the next available loan number instead of searching for one each time.
        self.next_generated_isbn = 978100000000
        self.load_metrics = {} # Store the execution times measured when loading the library.

    @property
    def today(self): # Use the fixed test date when supplied, otherwise use the current date.
        return self.as_of or date.today()

    @staticmethod
    def _index_add(index, key, value):# Create a set for the key if needed and add the new matching record.
        index.setdefault(key, set()).add(value)

    @staticmethod
    def _index_remove(index, key, value): # Remove the record from the index and delete the key if nothing remains.
        index[key].remove(value)
        if not index[key]:
            del index[key]

    def get_book(self, isbn):  # Validate the ISBN before using it to look up the book in the dictionary.
        isbn = clean_isbn(isbn)
        if isbn not in self.books:
            raise ValueError("Book ISBN not found.")
        return self.books[isbn]

    def get_member(self, member_id):# Clean the member ID before retrieving the member from the dictionary.
        member_id = member_id.strip().upper()
        if member_id not in self.members:
            raise ValueError("Member ID not found.")
        return self.members[member_id]



    def add_book(self, isbn, title, author, genre, quantity):
        isbn = clean_isbn(isbn)
        title, author, genre = (str(value).strip() for value in (title, author, genre))
        if isbn in self.books: # Prevent duplicate ISBNs because each book must have its own dictionary key.
            raise ValueError("ISBN already exists. Use Add Copies instead.")
        if not all((title, author, genre)): 	# Make sure the required book details have been entered.
            raise ValueError("Title, author and genre must not be empty.")
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Quantity must be a positive whole number.")
        book = Book(isbn, title, author, genre, quantity, quantity) # Create the new book with all its copies initially available.
        self.books[isbn] = book
        for field in FIELDS: # Add the ISBN to every relevant search index so the book can be found immediately.
            self._index_add(self.indexes[field], normalise(getattr(book, field)), isbn)
        self.data_changed = True
        return book



    def add_member(self, member_id, name, fines_pence=0):
        member_id, name = member_id.strip().upper(), name.strip()
        if not member_id or not name or member_id in self.members:
            raise ValueError("Member ID/name missing or member ID already exists.")
        if type(fines_pence) is not int or fines_pence < 0:
            raise ValueError("Invalid outstanding fine.")
        self.members[member_id] = Member(member_id, name, fines_pence)# Store the validated member using their unique ID as the dictionary key.
        self.data_changed = True


    def _change_stock(self, book, available_delta, total_delta=0):
        """Keep the availability index synchronised when stock crosses zero."""
        old_status = book.availability
        new_total = book.total_copies + total_delta	# Calculate the new stock figures before applying any changes.
        new_available = book.available_copies + available_delta
        if not 0 <= new_available <= new_total:	# Available copies must stay between zero and the total number owned.
            raise ValueError("Stock would become inconsistent.")
        book.total_copies, book.available_copies = new_total, new_available
        if old_status != book.availability:# Move the ISBN to the correct availability index if the book's status has changed.
            self._index_remove(self.indexes["availability"], old_status, book.isbn)
            self._index_add(self.indexes["availability"], book.availability, book.isbn)

    def _filters(self, filters):
        if not filters:
            raise ValueError("Enter at least one search parameter.")
        cleaned = {}# Build a dictionary containing only valid and consistently formatted search values.
        for field, value in filters.items():
            if field not in (*FIELDS, "isbn"):
                raise ValueError("Unknown search field.")
            value = clean_isbn(value) if field == "isbn" else normalise(value)
            if not value:
                raise ValueError("Search value must not be empty.")
            if field == "availability" and value not in ("available", "unavailable"): # Availability searches must use either available or unavailable.
                raise ValueError("Availability must be Available or Unavailable.")
            cleaned[field] = value
        return cleaned

    def search(self, filters):
        """Exact indexed search: average O(1 + R) for a single field.

        Multiple filters use set intersection, starting with the smallest
        set. No CSV reads, no catalogue scan and no mutation of the indexes.
        """
        filters = self._filters(filters) # Validate the search conditions before looking for matching records.
        matches = []# Collect the sets of ISBNs that match each search condition
        for field, value in filters.items():
            if field == "isbn": # ISBN searches use the book dictionary directly because the key is unique.
                matches.append({value} if value in self.books else set())
            else:
                matches.append(self.indexes[field].get(value, set()))
        # A single-field search can use its set directly without copying it.
        matches.sort(key=len) # Start with the smallest matching set to reduce the work needed for intersection.
        ids = matches[0]
        for group in matches[1:]:
            ids = ids.intersection(group)# Keep only the ISBNs that satisfy both search conditions.
            if not ids:# Stop searching early if there are no possible matches left.
                break
        return [self.books[isbn] for isbn in ids] # Retrieve the actual Book objects using the matching ISBNs.



    def linear_filter(self, filters, records=None):
        """Baseline for a fair comparison: same filters and matching results."""
        filters = self._filters(filters)
        if records is None:
            records = self.books.values()
# Check every book against all the search conditions to provide a linear-search comparison.
        return [book for book in records if all(
            normalise(getattr(book, field)) == value for field, value in filters.items())]



    def _register_loan(self, loan):
        """Register a historical or new loan and update its indexes/counter.

        Called only after validating the record. Initial history contributes
        to borrowing counts, but only ACTIVE loans reduce available stock.
        """
        book = self.get_book(loan.isbn)# Make sure the loan refers to a book and member that exist in the library.
        self.get_member(loan.member_id)
        if loan.loan_id in self.loans:# Prevent two loans from using the same unique loan ID.
            raise ValueError("Duplicate loan ID.")
        if loan.due_date < loan.borrowed_date or (loan.return_date is not None
                and loan.return_date < loan.borrowed_date): # Reject loan dates that do not follow a valid chronological order.
            raise ValueError("Loan dates are inconsistent.")
        pair = (loan.member_id, loan.isbn) # Use the member ID and ISBN together to identify an active borrowing request.
        if loan.return_date is None:# Only active loans reduce the number of available copies.
            if pair in self.active_by_pair:
                raise ValueError("Member already has an active loan for this book.")
            if book.available_copies == 0:
                raise ValueError("Active loans exceed available stock.")
            self._change_stock(book, -1)
            self.active_loans.add(loan.loan_id)
            self.active_by_pair[pair] = loan.loan_id
        else:
            self.inactive_loans.add(loan.loan_id)# Keep completed loans in the history without reducing current stock.
        self.loans[loan.loan_id] = loan # Store the loan and connect it to the relevant member and book indexes.
        self._index_add(self.member_loans, loan.member_id, loan.loan_id)
        self._index_add(self.book_loans, loan.isbn, loan.loan_id)
        book.times_borrowed += 1 # Increase the borrowing count whenever a successful loan is registered.
        # Update the next ID during loading; generating new IDs stays O(1).
        if loan.loan_id.startswith("L") and loan.loan_id[1:].isdigit():
            self.next_loan_number = max(self.next_loan_number, int(loan.loan_id[1:]) + 1)
        self.data_changed = True


    def _new_loan(self, book, member):
        today = self.today
        # Create a new loan with a unique ID and a due date 14 days from today.
        loan = Loan(f"L{self.next_loan_number:04d}", member.member_id, book.isbn,
                    today, today + timedelta(days=LOAN_PERIOD_DAYS))
        self._register_loan(loan)
        return loan         # Register the loan so that stock, borrowing counts and indexes are updated together.



    def _enqueue(self, book, member, joined):
        """Enqueue at the rear in O(1); duplicate check uses a set."""
        isbn, member_id = book.isbn, member.member_id
        # Members should borrow an available copy instead of joining its waiting queue.
        if book.available_copies > 0:
            raise ValueError("Book is available; borrow it instead of joining the waitlist.")
        if (member_id, isbn) in self.active_by_pair:
            raise ValueError("Member already has an active loan for this book.")
        if member_id in self.waitlist_members.get(isbn, set()): # Use the membership set to quickly reject duplicate waiting requests.
            raise ValueError("Member is already waiting for this book.")
        self.waitlists.setdefault(isbn, deque()).append(member_id) # Add the member to the back of the deque in FIFO order.
        self._index_add(self.waitlist_members, isbn, member_id)# Update the waiting indexes so the request can be found by book or member
        self._index_add(self.member_waitlists, member_id, isbn)
        self.waitlist_dates[(isbn, member_id)] = joined # Record when this member joined the book's waiting queue.
        self.data_changed = True
        return len(self.waitlists[isbn]) # The new member's position is the current length of the queue.

    def borrow(self, member_id, isbn):
        """Borrow an available copy or automatically join its FIFO waitlist.

        Average O(1) for the operation, assuming normal dictionary/set hashing
        and bounded record sizes. Returns ('loan', Loan) or ('waitlist', position).
        """
        member, book = self.get_member(member_id), self.get_book(isbn)
        if (member.member_id, book.isbn) in self.active_by_pair:  # Prevent a member from borrowing another copy of a book they already have on loan.
            raise ValueError("Member already has an active loan for this book.")
        if book.available_copies == 0:  # Join the waitlist if no copies are available, otherwise create a new loan.
            return "waitlist", self._enqueue(book, member, self.today)
        return "loan", self._new_loan(book, member)

    def _serve_waitlist(self, book):
        """Use popleft() to allocate copies in FIFO order.

        Each allocation is O(1) on average; K allocations cost O(K).
        Fulfilled requests are removed entirely, not kept as waiting history.
        """
        allocated = []
        isbn = book.isbn
        while book.available_copies > 0 and self.waitlists.get(isbn): # Keep serving waiting members while the book has available copies.
            member_id = self.waitlists[isbn].popleft() # Remove the first member from the deque so the longest-waiting member is served first.
            self._index_remove(self.waitlist_members, isbn, member_id) # Remove the fulfilled request from the waiting indexes and stored joining dates.
            self._index_remove(self.member_waitlists, member_id, isbn)
            del self.waitlist_dates[(isbn, member_id)]
            if not self.waitlists[isbn]:	# Delete the queue when there are no waiting members left.
                del self.waitlists[isbn]
                # Create a loan for the waiting member and record the successful allocation.
            allocated.append(self._new_loan(book, self.members[member_id]))
        return allocated

    def add_copies(self, isbn, quantity):
        book = self.get_book(isbn)
        if type(quantity) is not int or quantity <= 0:
            raise ValueError("Additional quantity must be a positive whole number.")
# Increase both the total stock and available copies by the requested quantity.
        self._change_stock(book, quantity, quantity)
        self.data_changed = True
        return self._serve_waitlist(book)        # Give the new copies to waiting members before making any remaining copies available.



    def return_book(self, member_id, isbn):
        """Close an active loan, charge any late fine ONCE, then serve FIFO."""
        member, book = self.get_member(member_id), self.get_book(isbn)
        pair = (member.member_id, book.isbn)
        loan_id = self.active_by_pair.get(pair) # Find the active loan directly using the member ID and ISBN.
        if loan_id is None: # Reject the return if the member has no active loan for this book.
            raise ValueError("This member has no active loan for this book.")
        loan = self.loans[loan_id]
        if self.today < loan.borrowed_date:
            raise ValueError("Today's date is before the loan's borrowed date.")
        loan.return_date = self.today # Record the return date to complete the loan.
        fine = loan.fine(self.today) # Calculate the final overdue fine and add it to the member's outstanding balance.
        member.fines_pence += fine
        self.active_loans.remove(loan_id) # Move the completed loan from the active set to the inactive set.
        self.inactive_loans.add(loan_id)
        del self.active_by_pair[pair] # Remove the active loan reference so the same loan cannot be returned twice.
        self._change_stock(book, 1) # Restore the returned copy to the available stock.
        self.data_changed = True
        return loan, fine, self._serve_waitlist(book) # Check the waiting queue and allocate the returned copy if someone is waiting.

    def loans_for(self, status="all", member_id=None, isbn=None):
        """Retrieve IDs from indexes, then merge sort newest borrowed date first."""
        if status not in ("all", "active", "inactive", "overdue"):
            raise ValueError("Unknown loan status.")
        groups = [] # This list is used to store the sets of loan IDs associated with the selected filters.
        if member_id is not None: # The member and book indexes are used to retrieve relevant loan IDs when specific identifiers are provided.
            groups.append(self.member_loans.get(self.get_member(member_id).member_id, set()))
        if isbn is not None:
            groups.append(self.book_loans.get(self.get_book(isbn).isbn, set()))
        if status in ("active", "overdue"):# The member and book indexes are used to retrieve relevant loan IDs when specific identifiers are provided.
            groups.append(self.active_loans)
        elif status == "inactive":
            groups.append(self.inactive_loans)
        if groups:
            groups.sort(key=len)# Sorting the groups by size allows the filtering process to begin with the smallest set, making it more efficient.
            ids = groups[0]
            for group in groups[1:]:
                ids = ids.intersection(group)
            records = [self.loans[loan_id] for loan_id in ids]
        else:
            records = list(self.loans.values())# If no filters have been provided, the system retrieves all loan records from the loan dictionary.
        if status == "overdue":# If no filters have been provided, the system retrieves all loan records from the loan dictionary.
            records = [loan for loan in records if loan.days_late(self.today) > 0]
        # Negative ordinal sorts descending; Loan ID is a deterministic tie-breaker.
        return merge_sort(records, lambda loan: (-loan.borrowed_date.toordinal(), loan.loan_id)) # If no filters have been provided, the system retrieves all loan records from the loan dictionary.

    def member_summary(self, member_id):
        member = self.get_member(member_id)
        ids = self.member_loans.get(member.member_id, set())# The member loan index is used to retrieve all loan IDs associated with the selected member.
        active = ids.intersection(self.active_loans)# A set intersection is used to identify which of the member's loans are currently active.
        accrued = sum(self.loans[loan_id].fine(self.today) for loan_id in active)# The total accrued fine is calculated by adding together the overdue fines from all of the member's active loans.
        return member, len(active), len(ids) - len(active), accrued # The number of inactive loans is calculated by subtracting the active loan count from the member's total loan count.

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
        # Number each waiting member from position one using the current deque order.
        for isbn in sorted(self.member_waitlists.get(member.member_id, set())):
            queue = self.waitlists[isbn]
            result.append((isbn, queue.index(member.member_id) + 1, len(queue),            # Find the member's current position in each queue and convert the index to a position starting at one.
                           self.waitlist_dates[(isbn, member.member_id)]))
        return result

    def sorted_books(self, field): # This dictionary defines the sorting key used for each of the available catalogue sorting options.
        keys = {
            "title": lambda b: (normalise(b.title), b.isbn),
            "author": lambda b: (normalise(b.author), b.isbn),
            "isbn": lambda b: b.isbn,
            "availability": lambda b: (-b.available_copies, b.isbn),
            "popularity": lambda b: (-b.times_borrowed, b.isbn),
        }
        if field not in keys: # This condition ensures that the system only accepts sorting fields that are supported by the application.
            raise ValueError("Unknown sorting field.")
        return merge_sort(list(self.books.values()), keys[field]) # Merge Sort is applied to a temporary list of books so that the records can be sorted without modifying the original catalogue dictionary.


    def generate_books(self, count, min_copies, max_copies):
        """Generate unique books in the LIVE catalogue, updating every index."""
        if (any(type(n) is not int for n in (count, min_copies, max_copies)) # This condition ensures that the requested number of books and the minimum and maximum copy quantities are valid before generation begins.
                or not 1 <= count <= MAX_BENCHMARK_SIZE or not 1 <= min_copies <= max_copies):
            raise ValueError("Invalid record count or copy range.")
        genres = ("Computing", "Business", "Engineering", "Science", "History", "Literature")
        topics = ("Foundations", "Practical Guide", "Principles", "Advanced Studies", "Handbook")
        for _ in range(count): # This loop repeats the book generation process until the requested number of books has been added.
            while True:
                isbn = isbn13(self.next_generated_isbn) # A new ISBN is generated using the current counter, which is then incremented for the next book.
                self.next_generated_isbn += 1
                if isbn not in self.books: # This condition checks whether the generated ISBN already exists in the catalogue to prevent duplicate book records.
                    break
            genre = random.choice(genres) # The genre, title and author are randomly selected to provide a variety of books within the generated catalogue.
            title = f"{random.choice(topics)} of {genre} {isbn[-7:-1]}"
            author = random.choice(("Alex Morgan", "Sam Taylor", "Jordan Wilson", "Casey Brown"))
            self.add_book(isbn, title, author, genre, random.randint(min_copies, max_copies)) # The existing add-book method is used to ensure that each generated book is added to both the catalogue dictionary and the relevant search indexes.
        return count



    def validate(self):
        """Reconstruct indexes/counters to verify consistency (used in tests/load).

        This is deliberately NOT called on every loan, which would add a full
        catalogue/history scan to an otherwise efficient operation.
        """
        indexes = {field: {} for field in FIELDS} # Temporary indexes and counters are created so that they can be compared with the existing library structures to check for inconsistencies.
        member_loans, book_loans, pairs = {}, {}, {}
        active, inactive = set(), set()
        counts, used = {}, {}
        for loan_id, loan in self.loans.items(): # This loop goes through the loan history to reconstruct the expected loan indexes and borrowing counts.
            if loan_id != loan.loan_id or loan.isbn not in self.books or loan.member_id not in self.members:
                raise ValueError("Invalid loan reference.")
            self._index_add(member_loans, loan.member_id, loan_id)
            self._index_add(book_loans, loan.isbn, loan_id)
            counts[loan.isbn] = counts.get(loan.isbn, 0) + 1 # The borrowing count for each book is calculated by recording how many times it has been successfully borrowed.
            if loan.return_date is None: # The borrowing count for each book is calculated by recording how many times it has been successfully borrowed.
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
        for isbn, book in self.books.items(): # Each book is checked to ensure that its stock quantities and borrowing count are consistent with its loan history.
            if (not 0 <= book.available_copies <= book.total_copies
                    or book.total_copies - used.get(isbn, 0) != book.available_copies
                    or counts.get(isbn, 0) != book.times_borrowed):
                raise ValueError("Stock or borrowing counter is inconsistent.")
            for field in FIELDS:
                self._index_add(indexes[field], normalise(getattr(book, field)), isbn)
        if indexes != self.indexes: # This condition checks whether the existing search indexes match those reconstructed from the catalogue.
            raise ValueError("Book search indexes are inconsistent.")
        reverse, members, waiting_pairs = {}, {}, set()
        for isbn, queue in self.waitlists.items(): # Each waiting queue is checked to ensure that it contains valid members, has no duplicate entries and belongs to a book with no available copies.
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
        return True # If execution reaches this point, all consistency checks have passed and the library structures are consistent.


# ---------------- CSV STORAGE: STARTUP AND OPTIONAL EXIT EXPORT ----------------

class CSVStorage:
    """Read four source CSVs and export new copies. Never overwrite input files."""
    # Define the required column names for each of the four CSV datasets.
    SCHEMAS = {
        "books": ("isbn", "title", "author", "genre", "total_copies"),
        "members": ("member_id", "name", "outstanding_fines"),
        "loans": ("loan_id", "member_id", "isbn", "borrowed_date", "due_date", "return_date", "status"),
        "waitlists": ("isbn", "member_id", "position", "date_joined"),
    }

    @classmethod
    def _read(cls, folder, name):
        path = folder / f"{name}.csv" # The source CSV file is opened in read-only mode to prevent its original contents from being modified during loading.
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file) # DictReader is used to read each row as a dictionary, with the CSV column names serving as dictionary keys.
            if not set(cls.SCHEMAS[name]).issubset(reader.fieldnames or ()): 
                raise ValueError(f"{path.name}: missing required CSV columns.") # This validation ensures that the CSV file contains all the required columns before its records are processed.
            rows = []
            for line, row in enumerate(reader, 2): # Each row is processed alongside its line number so that the exact location of any invalid data can be reported.
                if None in row or any(row.get(field) is None for field in cls.SCHEMAS[name]):
                    raise ValueError(f"{path.name} line {line}: malformed row.")
                rows.append({field: row[field].strip() for field in cls.SCHEMAS[name]})
            return rows

    @classmethod
    def load(cls, folder, as_of=None):
        folder = Path(folder)
        start = perf_counter_ns() # The timer is started here to measure the total time taken to load and prepare the library.
        rows = {name: cls._read(folder, name) for name in cls.SCHEMAS} # All four CSV files are read before their records are used to construct the library's data structures.
        read_ns = perf_counter_ns() - start
        build_start = perf_counter_ns()
        library = Library(as_of) # An empty library instance is created to store and manage the records loaded from the CSV files.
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
                        library._register_loan(loan) # Each existing loan is registered so that the stock quantities, borrowing counts and related loan indexes can be reconstructed.
                else:
                    # Position is stored in the CSV to preserve FIFO on reload.
                    # Rebuild deques in that order, even if rows were rearranged.
                    ordered = sorted(rows[name], key=lambda row: (row["isbn"], int(row["position"]))) # The waiting requests are sorted according to their saved positions to preserve the original First In, First Out (FIFO) order.
                    for row in ordered:
                        book = library.get_book(row["isbn"])
                        member = library.get_member(row["member_id"])
                        if int(row["position"]) != len(library.waitlists.get(book.isbn, ())) + 1:
                            raise ValueError("Waitlist positions must be consecutive starting at 1.") # This validation ensures that the waiting positions start from one and follow a consecutive order without any gaps.
                        library._enqueue(book, member, date.fromisoformat(row["date_joined"]))
            except (ValueError, KeyError) as error:
                raise ValueError(f"{name}.csv: {error}") from None
        build_ns = perf_counter_ns() - build_start
        check_start = perf_counter_ns()
        library.validate() # The completed library is validated to ensure that its records and data structures are consistent before the user accesses the main menu.
        library.load_metrics = {"CSV read / row parsing": read_ns,              # Separate loading times are recorded to show how long the application spends reading, constructing and validating the library.
                                "Build records and data structures": build_ns,
                                "Consistency validation": perf_counter_ns() - check_start,
                                "Total load": perf_counter_ns() - start}
        library.data_changed = False  # Loading the initial records is not an edit.
        return library

    @classmethod
    def _write(cls, folder, name, rows):
        with (folder / f"{name}.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(cls.SCHEMAS[name])    # Write the required column headings before saving the records.
            writer.writerows(rows)

    @classmethod
    def export(cls, library, export_root):
        """Write a complete session to a NEW timestamped folder.

        Stage files first; publish the folder only after all writes succeed.
        This avoids presenting a partially saved session as a complete export.
        """
        library.validate() # The library is validated before exporting to ensure that its records and data structures are consistent.
        export_root = Path(export_root)
        export_root.mkdir(parents=True, exist_ok=True)
        folder = export_root / datetime.now().strftime("%Y-%m-%d_%H%M%S_%f") # A unique timestamp is used to identify each export folder and prevent previously saved sessions from being overwritten.
        staging = Path(tempfile.mkdtemp(prefix=".pending_", dir=export_root)) # A temporary folder is created to hold the CSV files until the entire export process has been completed successfully.
        try:
            cls._write(staging, "books", ((b.isbn, b.title, b.author, b.genre, b.total_copies) # The current in-memory records for books, members, loans and active waiting requests are written to their respective CSV files.
                                          for b in library.books.values()))
            cls._write(staging, "members", ((m.member_id, m.name, f"{Decimal(m.fines_pence) / 100:.2f}")
                                            for m in library.members.values()))
            cls._write(staging, "loans", ((l.loan_id, l.member_id, l.isbn, l.borrowed_date, l.due_date,
                                           l.return_date or "", l.status) for l in library.loans_for()))
            cls._write(staging, "waitlists", ((isbn, member_id, position, library.waitlist_dates[(isbn, member_id)])
                                               for isbn, queue in library.waitlists.items()
                                               for position, member_id in enumerate(queue, 1)))
            staging.rename(folder) # The temporary folder is renamed to its final export name only after all four CSV files have been saved successfully.
        except Exception:
            shutil.rmtree(staging, ignore_errors=True) # If an error occurs during the export process, the temporary folder and any incomplete files are removed.
            raise
        library.data_changed = False # The data change flag is reset to indicate that all changes made during the current session have been successfully saved.
        return folder


# ---------------- PERFORMANCE EVALUATION (ISOLATED FROM LIVE DATA) ----------------

def timed(operation):
    """Return the result and elapsed nanoseconds, excluding printing/input."""
    start = perf_counter_ns() # Record the start time immediately before running the selected operation.
    result = operation()
    return result, perf_counter_ns() - start # Return the operation's result together with its elapsed time in nanoseconds.


def median_time(operation, repeats=1, runs=7):
    """Median nanoseconds per operation, using repeated calls for tiny lookups."""
    samples = [] # This list is used to store the timing results from each run before calculating the median execution time.
    for _ in range(runs): # Each operation is repeated several times to obtain a more reliable measurement, particularly when its execution time is very small.
        start = perf_counter_ns()
        for _ in range(repeats):
            operation()
        samples.append((perf_counter_ns() - start) / repeats) # The total elapsed time is divided by the number of repetitions to calculate the average execution time per operation.
    return median(samples) # The median execution time is used to reduce the influence of unusually fast or slow measurements on the final result.


def check_size(n): # The median execution time is used to reduce the influence of unusually fast or slow measurements on the final result.
    if type(n) is not int or not 1 <= n <= MAX_BENCHMARK_SIZE:
        raise ValueError(f"Enter a size from 1 to {MAX_BENCHMARK_SIZE:,}.")


def sample_books(n):
    """Deterministic synthetic records for benchmarking; not live library data."""
    check_size(n)
    rng = random.Random(607) # Use a fixed random seed so benchmark datasets can be reproduced
    return [Book(isbn13(978200000000 + i), f"Study Book {i + 1}", f"Author {i % 20}",  # Generate temporary books for performance testing without adding them to the real library.
                 "Computing" if i % 5 == 0 else "Science", 5, 0 if i % 3 == 0 else 5,
                 rng.randrange(100)) for i in range(n)]


def loading_benchmark(records):
    """Compare construction from the SAME already-parsed Book objects.

    List/deque contain references; the dict additionally builds an ISBN hash
    index. CSV I/O, record generation and validation are excluded.
    """
    return {                    # Build each data structure from the same records so CSV reading and book generation do not affect the comparison.
        "List": median_time(lambda: list(records)),
        "Dictionary": median_time(lambda: {book.isbn: book for book in records}),
        "Deque": median_time(lambda: deque(records)),
    }


def isbn_benchmark(records, target):
    """Compare the same exact ISBN query; preparation is outside lookup timing."""
    target = clean_isbn(target)
    lookup = {book.isbn: book for book in records}# The ISBN dictionary is constructed before testing so that the lookup time can be measured independently of the dictionary creation time.
    ordered, preparation = timed(lambda: merge_sort(records, lambda book: book.isbn)) # The records are sorted before performing binary search, with the preparation time measured separately from the search execution time.
    results = [linear_search(records, target), binary_search(ordered, target), lookup.get(target)] # The results from all three searching methods are compared to ensure that they return the same book before their performance is evaluated.
    if not results[0] == results[1] == results[2]:
        raise RuntimeError("Search methods returned different results.")
    loops = max(1, min(1000, 100_000 // max(1, len(records)))) # The number of linear search repetitions is reduced as the dataset grows to prevent the performance test from taking unnecessarily long.
    return {
        "Linear": median_time(lambda: linear_search(records, target), loops),
        "Binary": median_time(lambda: binary_search(ordered, target), 1000),
        "Dictionary": median_time(lambda: lookup.get(target), 1000),
        "Sort prep": preparation,
    }, results[0]



def search_benchmark(n):
    """Measure last/missing ISBN, genre and multi-field searches separately."""
    records = sample_books(n) # An independent catalogue is generated with the requested number of books to evaluate performance at different dataset sizes.
    # Build temporary indexes from identical records before timing.
    lab = Library() # A separate library instance is created for performance testing so that the original catalogue and its records remain unchanged.
    for book in records: # The temporary search indexes are constructed before testing so that their creation time does not affect the search measurements.
        lab.books[book.isbn] = book
        for field in FIELDS:
            lab._index_add(lab.indexes[field], normalise(getattr(book, field)), book.isbn)
    lookup = lab.books
    ordered, preparation = timed(lambda: merge_sort(records, lambda book: book.isbn))
    loops = max(1, min(1000, 100_000 // n))
    result = {}
    for label, target in (("Last", records[-1].isbn), ("Missing", "0000000000000")): # The last ISBN and a non-existent ISBN are selected to demonstrate the worst-case behaviour of linear search, where every record must be checked.
        if not linear_search(records, target) == binary_search(ordered, target) == lookup.get(target): # The search results are checked to ensure that the searching methods produce consistent results before their execution times are compared.
            raise RuntimeError("ISBN search results disagree.")
        result[f"{label} linear"] = median_time(lambda: linear_search(records, target), loops)
        result[f"{label} binary"] = median_time(lambda: binary_search(ordered, target), 1000)
        result[f"{label} dict"] = median_time(lambda: lookup.get(target), 1000)
    result["Sort prep"] = preparation
    for label, filters in (("Genre", {"genre": "Computing"}), # Linear filtering and indexed filtering are tested using identical search criteria to provide a fair performance comparison.
                           ("Multi", {"genre": "Computing", "availability": "available"})):
        linear = lab.linear_filter(filters, records)
        indexed = lab.search(filters)
        if {b.isbn for b in linear} != {b.isbn for b in indexed}: # The ISBNs returned by both filtering methods are compared to ensure that neither method produces missing or unexpected results.
            raise RuntimeError("Indexed and linear results disagree.")
        result[f"{label} linear"] = median_time(lambda: lab.linear_filter(filters, records), loops) # The number of matching records is recorded because the size of the returned results can also influence search execution time.
        result[f"{label} indexed"] = median_time(lambda: lab.search(filters), loops)
        result[f"{label} matches"] = len(indexed)
    return result



def waitlist_benchmark(n):
    """Measure front removal and append, not queue construction.

    Each of seven samples starts with N items. Time a short batch of removals
    (at most 10% of N and at most 100) so size stays close to N.
    """
    check_size(n)
    repeats = max(1, min(100, n // 10)) # The number of repetitions is limited to prevent the queue from becoming significantly smaller than its original benchmark size.
    results = {}
    for label, constructor in (("List", list), ("Deque", deque)): # The same experiment is performed using both a Python list and a deque to provide a fair comparison of their performance.
        removes, appends = [], []
        for _ in range(7):
            # A fresh queue is created before each measurement so that its construction time is excluded from the operation being tested.
            queue = constructor(range(n))  # Setup excluded from timer.
            remove = (lambda: queue.pop(0)) if label == "List" else queue.popleft # The pop(0) method is used for the list, while popleft() is used for the deque, as both methods remove the first item from the queue.
            start = perf_counter_ns()
            for _ in range(repeats):
                remove()
            removes.append((perf_counter_ns() - start) / repeats) # The total removal time is divided by the number of repetitions to calculate the average execution time for removing one item from the front of the queue.
            queue = constructor(range(n)) # The queue is reconstructed to its original size so that the append test is not affected by the previous removal operations.
            start = perf_counter_ns()
            for i in range(repeats):
                queue.append(i)
            appends.append((perf_counter_ns() - start) / repeats) # The total append time is divided by the number of repetitions to calculate the average execution time for adding one item to the back of the queue.
        results[f"{label} remove"] = median(removes) # The median removal and append times are recorded for each data structure to reduce the influence of unusual timing measurements.
        results[f"{label} append"] = median(appends)
    return results


def sorting_benchmark(n):
    records = sample_books(n) # A separate dataset of books is generated to measure the performance of Merge Sort without modifying the original catalogue.
    key = lambda book: (-book.times_borrowed, book.isbn) # The sorting key ranks books according to their borrowing counts and uses the ISBN to determine the order when two or more books have the same count.
    if merge_sort(records, key) != sorted(records, key=key): # The results produced by the implemented Merge Sort algorithm are compared with Python's built-in sorting function to verify that the books are correctly ordered.
        raise RuntimeError("Merge sort verification failed.")
    return {"Merge sort ranking": median_time(lambda: merge_sort(records, key))} # The median execution time is calculated across multiple runs to obtain a more reliable measurement of the time taken to rank the generated catalogue.
