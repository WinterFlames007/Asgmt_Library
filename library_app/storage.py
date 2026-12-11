"""CSV snapshots: commit four related tables through one atomic CURRENT pointer.

The command-line application holds a single-writer lock. Never edit a running
instance's data. A failed save before pointer replacement leaves the old snapshot
current. Previous snapshots are retained as backups.
"""
import csv
import os
import re
import uuid
from dataclasses import asdict, fields
from pathlib import Path
from .models import Book, Member, Loan
from .core import Library, LibraryError, iso, number

SCHEMAS = {
    'Books.csv': [f.name for f in fields(Book)],
    'Members.csv': [f.name for f in fields(Member)],
    'Loans.csv': [f.name for f in fields(Loan)],
    'Waitlists.csv': ['book_id', 'position', 'member_id'],
}


class StorageError(Exception):
    """A file could not be read, validated, or saved safely."""


def tables(library):
    return {
        'Books.csv': [asdict(b) for b in library.books()],
        'Members.csv': [asdict(m) for m in library.members()],
        'Loans.csv': [asdict(l) for l in library.history()],
        'Waitlists.csv': [dict(book_id=b.book_id, position=i, member_id=m)
                         for b in library.books()
                         for i, m in enumerate(library.waitlist(b.book_id), 1)],
    }


def decode(data):
    """Validate all tables and relationships before exposing a Library instance."""
    lib = Library()
    for row in data['Books.csv']:
        b = dict(row)
        for key in ('total_copies', 'available_copies', 'borrow_count', 'pages'):
            b[key] = number(int(b[key]), key)
        if b['available_copies'] > b['total_copies']:
            raise LibraryError('Available copies exceed total copies.')
        lib.add_book(b['book_id'], b['isbn'], b['title'], b['author'], b['genre'],
                     b['total_copies'], b['publisher'], b['pages'])
        book = lib._book(b['book_id'])
        lib._copies(book, b['available_copies'] - b['total_copies'])
        book.borrow_count = b['borrow_count']
    for row in data['Members.csv']:
        lib.register_member(row['member_id'], row['name'], row['badge'], row['contact'], row['course'])
        lib._members[row['member_id']].fines_pence = number(int(row['fines_pence']), 'Fine balance')
    active_counts = {b.book_id: 0 for b in lib._books.values()}
    all_counts = {b.book_id: 0 for b in lib._books.values()}
    fine_totals = {m: 0 for m in lib._members}
    for row in data['Loans.csv']:
        loan = Loan(**{**row, 'fine_pence': number(int(row['fine_pence']), 'Loan fine')})
        identifier = int(loan.loan_id)
        if identifier < 1 or str(identifier) != loan.loan_id or loan.loan_id in lib._loans:
            raise LibraryError('Loan IDs must be unique positive integers.')
        lib._book(loan.book_id); lib._member(loan.member_id)
        start, due = iso(loan.borrowed_on), iso(loan.due_on)
        if due < start:
            raise LibraryError('A due date precedes its borrowing date.')
        if loan.returned_on:
            returned = iso(loan.returned_on)
            if returned < start:
                raise LibraryError('A return date precedes its borrowing date.')
            overdue_days = max(0, (returned - due).days)
            if loan.fine_pence != overdue_days * lib.DAILY_FINE_PENCE:
                raise LibraryError('A completed loan has an incorrect fine.')
            fine_totals[loan.member_id] += loan.fine_pence
        else:
            pair = (loan.member_id, loan.book_id)
            if pair in lib._active or loan.fine_pence:
                raise LibraryError('Duplicate active loan or fine on an unreturned loan.')
            lib._active[pair] = loan.loan_id
            lib._member_loans[loan.member_id].add(loan.loan_id)
            active_counts[loan.book_id] += 1
        all_counts[loan.book_id] += 1
        lib._loans[loan.loan_id] = loan
        lib._next_loan = max(lib._next_loan, identifier + 1)
    for b in lib._books.values():
        if b.total_copies - b.available_copies != active_counts[b.book_id]:
            raise LibraryError(f'Copy count does not match active loans for book {b.book_id}.')
        if b.borrow_count != all_counts[b.book_id]:
            raise LibraryError(f'Borrowing count does not match history for book {b.book_id}.')
    for m in lib._members.values():
        if m.fines_pence > fine_totals[m.member_id]:
            raise LibraryError('Outstanding fines exceed recorded assessed fines.')
    for row in data['Waitlists.csv']:
        book, member = lib._book(row['book_id']), lib._member(row['member_id'])
        q, seen = lib._queues[book.isbn], lib._queued[book.isbn]
        if (int(row['position']) != len(q) + 1 or member.member_id in seen
                or (member.member_id, book.book_id) in lib._active or book.available):
            raise LibraryError('Invalid queue order, duplicate, active borrower, or available queued book.')
        q.append(member.member_id); seen.add(member.member_id)
    return lib


class CSVStorage:
    def __init__(self, root):
        self.root = Path(root)
        self._locked = False

    def acquire(self):
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with (self.root / '.writer.lock').open('x', encoding='utf-8') as f:
                f.write(str(os.getpid()))
            self._locked = True
        except FileExistsError:
            raise StorageError('Data is locked. Close the other instance. After a crash, follow DEPLOYMENT.md.') from None

    def release(self):
        if self._locked:
            (self.root / '.writer.lock').unlink(missing_ok=True)
            self._locked = False

    def current_folder(self):
        pointer = self.root / 'CURRENT'
        if not pointer.exists():
            return self.root
        name = pointer.read_text(encoding='utf-8').strip()
        if not re.fullmatch(r'[0-9a-f]{32}', name):
            raise StorageError('Invalid CURRENT snapshot pointer.')
        return self.root / 'snapshots' / name

    def load(self):
        try:
            folder = self.current_folder()
            data = {}
            for name, header in SCHEMAS.items():
                with (folder / name).open(newline='', encoding='utf-8-sig') as f:
                    reader = csv.DictReader(f)
                    if reader.fieldnames != header:
                        raise StorageError(f'{name}: incorrect or missing CSV header.')
                    data[name] = list(reader)
                    if any(None in r or any(v is None for v in r.values()) for r in data[name]):
                        raise StorageError(f'{name}: incorrect column count.')
            return decode(data)
        except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
            raise StorageError(f'Cannot load data: {exc}') from exc

    def save(self, library):
        if not self._locked:
            raise StorageError('Acquire the writer lock before saving.')
        temporary_pointer = None
        try:
            data = tables(library)
            decode(data)  # Do not persist a logically inconsistent state.
            name = uuid.uuid4().hex
            folder = self.root / 'snapshots' / name
            folder.mkdir(parents=True)
            for filename, header in SCHEMAS.items():
                with (folder / filename).open('w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=header)
                    writer.writeheader(); writer.writerows(data[filename])
                    f.flush(); os.fsync(f.fileno())
            temporary_pointer = self.root / (name + '.tmp')
            with temporary_pointer.open('w', encoding='utf-8') as f:
                f.write(name + '\n'); f.flush(); os.fsync(f.fileno())
            os.replace(temporary_pointer, self.root / 'CURRENT')
        except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
            raise StorageError(f'Save failed; previous committed data retained: {exc}') from exc
        finally:
            if temporary_pointer is not None:
                try:
                    temporary_pointer.unlink(missing_ok=True)
                except OSError:
                    pass
