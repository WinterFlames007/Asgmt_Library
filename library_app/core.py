"""In-memory library service: dictionaries, search indexes, FIFO queues.

Public record queries return copies so callers cannot accidentally corrupt indexes.
Persistence is deliberately separate from the algorithms measured by benchmark.py.
"""
from collections import deque
from copy import deepcopy
from datetime import date, timedelta
from .models import Book, Member, Loan


class LibraryError(ValueError):
    """A readable validation or business-rule error."""


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise LibraryError(f'{label} cannot be blank.')
    value = value.strip()
    if any(ord(c) < 32 for c in value):
        raise LibraryError(f'{label} cannot contain control characters.')
    return value


def number(value, label, minimum=0, maximum=10**9):
    if type(value) is not int or not minimum <= value <= maximum:
        raise LibraryError(f'{label} must be a whole number from {minimum} to {maximum}.')
    return value


def iso(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError()
        return parsed
    except (ValueError, TypeError):
        raise LibraryError('Dates must be valid YYYY-MM-DD dates.') from None


def merge_sort_books(items):
    """Stable O(B log B) ranking; ties use ISBN for reproducibility."""
    if len(items) < 2:
        return list(items)
    mid = len(items) // 2
    left, right = merge_sort_books(items[:mid]), merge_sort_books(items[mid:])
    result, i, j = [], 0, 0
    key = lambda b: (-b.borrow_count, b.isbn)
    while i < len(left) and j < len(right):
        if key(left[i]) <= key(right[j]):
            result.append(left[i]); i += 1
        else:
            result.append(right[j]); j += 1
    result.extend(left[i:]); result.extend(right[j:])
    return result


class Library:
    SEARCH_FIELDS = ('book_id', 'isbn', 'title', 'author', 'genre', 'availability')
    DAILY_FINE_PENCE = 50
    WAITLIST_LOAN_DAYS = 14

    def __init__(self):
        self._books = {}  # ISBN -> Book
        self._members = {}
        self._loans = {}
        self._active = {}  # (member ID, book ID) -> loan ID
        self._member_loans = {}  # member ID -> active loan IDs
        self._queues = {}  # ISBN -> deque(member IDs)
        self._queued = {}  # ISBN -> set(member IDs), for duplicate checks
        self._index = {field: {} for field in self.SEARCH_FIELDS}
        self._next_loan = 1

    def _book(self, book_id):
        book_id = text(book_id, 'Book ID')
        matches = self._index['book_id'].get(book_id.casefold())
        if not matches:
            raise LibraryError('Book ID not found.')
        return self._books[next(iter(matches))]

    def _member(self, member_id):
        member_id = text(member_id, 'Member ID')
        if member_id not in self._members:
            raise LibraryError('Member ID not found.')
        return self._members[member_id]

    def _key(self, book, field):
        return str(book.available).casefold() if field == 'availability' else getattr(book, field).casefold()

    def _index_book(self, book, remove=False):
        for field in self.SEARCH_FIELDS:
            key = self._key(book, field)
            if remove:
                bucket = self._index[field][key]
                bucket.remove(book.isbn)
                if not bucket:
                    del self._index[field][key]
            else:
                self._index[field].setdefault(key, set()).add(book.isbn)

    def _copies(self, book, difference):
        self._index_book(book, remove=True)
        book.available_copies += difference
        self._index_book(book)

    def add_book(self, book_id, isbn, title, author, genre, copies, publisher='', pages=0):
        values = [text(v, n) for v, n in zip((book_id, isbn, title, author, genre),
                  ('Book ID', 'ISBN', 'Title', 'Author', 'Genre'))]
        book_id, isbn, title, author, genre = values
        number(copies, 'Copies'); number(pages, 'Pages')
        if book_id.casefold() in self._index['book_id'] or isbn.casefold() in self._index['isbn']:
            raise LibraryError('Book ID or ISBN already exists.')
        # ISBNs remain strings. Leading zeros are significant.
        book = Book(book_id, isbn, title, author, genre, copies, copies, publisher=publisher, pages=pages)
        self._books[isbn] = book
        self._queues[isbn] = deque()
        self._queued[isbn] = set()
        self._index_book(book)
        return deepcopy(book)

    def register_member(self, member_id, name, badge='', contact='', course=''):
        member_id, name = text(member_id, 'Member ID'), text(name, 'Name')
        if member_id in self._members:
            raise LibraryError('Member ID already exists.')
        member = Member(member_id, name, badge=badge, contact=contact, course=course)
        self._members[member_id] = member
        self._member_loans[member_id] = set()
        return deepcopy(member)

    def books(self):
        return deepcopy(list(self._books.values()))

    def members(self):
        return deepcopy(list(self._members.values()))

    def search(self, **criteria):
        """Case-insensitive exact matching; multiple filters use AND semantics."""
        if not criteria:
            raise LibraryError('Supply at least one search field.')
        buckets = []
        for field, value in criteria.items():
            if field not in self.SEARCH_FIELDS:
                raise LibraryError(f'Unknown search field: {field}')
            key = text(str(value), 'Search value').casefold()
            if field == 'availability' and key not in ('true', 'false'):
                raise LibraryError('Availability must be true or false.')
            buckets.append(self._index[field].get(key, set()))
        buckets.sort(key=len)
        result = buckets[0].copy()
        for bucket in buckets[1:]:
            result.intersection_update(bucket)
        return [deepcopy(self._books[k]) for k in result]

    def _lend(self, book, member, days, today):
        loan_id = str(self._next_loan)
        self._next_loan += 1
        loan = Loan(loan_id, member.member_id, book.book_id,
                    today.isoformat(), (today + timedelta(days=days)).isoformat())
        self._loans[loan_id] = loan
        self._active[(member.member_id, book.book_id)] = loan_id
        self._member_loans[member.member_id].add(loan_id)
        self._copies(book, -1)
        book.borrow_count += 1
        return deepcopy(loan)

    def borrow(self, book_id, member_id, days=14, today=None):
        book, member = self._book(book_id), self._member(member_id)
        number(days, 'Loan days', 1, 365)
        today = today or date.today()
        if today > date.max - timedelta(days=days):
            raise LibraryError('Due date would exceed the supported date range.')
        pair = (member.member_id, book.book_id)
        if pair in self._active:
            raise LibraryError('This member already has an active loan for this book.')
        if member.member_id in self._queued[book.isbn]:
            raise LibraryError('This member is already on the waitlist.')
        if not book.available:
            self._queues[book.isbn].append(member.member_id)
            self._queued[book.isbn].add(member.member_id)
            return 'queued', None
        return 'borrowed', self._lend(book, member, days, today)

    def _serve_queue(self, book, today):
        allocated = []
        while book.available and self._queues[book.isbn]:
            member_id = self._queues[book.isbn].popleft()
            self._queued[book.isbn].remove(member_id)
            allocated.append(self._lend(book, self._members[member_id], self.WAITLIST_LOAN_DAYS, today))
        return allocated

    def return_book(self, book_id, member_id, today=None):
        book, member = self._book(book_id), self._member(member_id)
        loan_id = self._active.get((member.member_id, book.book_id))
        if loan_id is None:
            raise LibraryError('No matching active loan was found.')
        today = today or date.today()
        loan = self._loans[loan_id]
        if today < iso(loan.borrowed_on):
            raise LibraryError('Return date cannot precede borrowing date.')
        if self._queues[book.isbn] and today > date.max - timedelta(days=self.WAITLIST_LOAN_DAYS):
            raise LibraryError('Automatic loan due date would exceed the supported date range.')
        fine = max(0, (today - iso(loan.due_on)).days) * self.DAILY_FINE_PENCE
        loan.returned_on, loan.fine_pence = today.isoformat(), fine
        member.fines_pence += fine
        del self._active[(member.member_id, book.book_id)]
        self._member_loans[member.member_id].remove(loan_id)
        self._copies(book, 1)
        return fine, self._serve_queue(book, today)

    def member_loans(self, member_id):
        member = self._member(member_id)
        return [deepcopy(self._loans[k]) for k in self._member_loans[member.member_id]]

    def history(self):
        return deepcopy(list(self._loans.values()))

    def waitlist(self, book_id):
        return list(self._queues[self._book(book_id).isbn])

    def cancel_waitlist(self, book_id, member_id):
        book, member = self._book(book_id), self._member(member_id)
        if member.member_id not in self._queued[book.isbn]:
            raise LibraryError('Member is not on this waitlist.')
        self._queues[book.isbn].remove(member.member_id)
        self._queued[book.isbn].remove(member.member_id)

    def add_copies(self, book_id, quantity, today=None):
        book = self._book(book_id)
        number(quantity, 'Copies to add', 1)
        number(book.total_copies + quantity, 'Total copies')
        today = today or date.today()
        if self._queues[book.isbn] and today > date.max - timedelta(days=self.WAITLIST_LOAN_DAYS):
            raise LibraryError('Automatic loan due date would exceed the supported date range.')
        book.total_copies += quantity
        self._copies(book, quantity)
        return self._serve_queue(book, today)

    def remove_copies(self, book_id, quantity):
        book = self._book(book_id)
        number(quantity, 'Copies to remove', 1)
        if quantity > book.available_copies:
            raise LibraryError('Cannot remove copies that are on loan or do not exist.')
        book.total_copies -= quantity
        self._copies(book, -quantity)

    def delete_book(self, book_id):
        book = self._book(book_id)
        if any(l.book_id == book.book_id for l in self._loans.values()) or self._queues[book.isbn]:
            raise LibraryError('Cannot delete a book with loan history or a waitlist; remove available copies instead.')
        self._index_book(book, remove=True)
        del self._books[book.isbn]; del self._queues[book.isbn]; del self._queued[book.isbn]

    def delete_member(self, member_id):
        member = self._member(member_id)
        if (member.fines_pence or any(l.member_id == member.member_id for l in self._loans.values())
                or any(member.member_id in q for q in self._queued.values())):
            raise LibraryError('Cannot delete a member with fines, loan history, or a waitlist entry.')
        del self._members[member.member_id]; del self._member_loans[member.member_id]

    def pay_fine(self, member_id, pence):
        member = self._member(member_id)
        number(pence, 'Payment in pence', 1)
        if pence > member.fines_pence:
            raise LibraryError('Payment exceeds the outstanding fine.')
        member.fines_pence -= pence
        return member.fines_pence

    def most_borrowed(self, limit=10):
        number(limit, 'Number of results', 1)
        return deepcopy(merge_sort_books(list(self._books.values()))[:limit])
