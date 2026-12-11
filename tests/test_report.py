"""The ten cases in Table 1 of the CMP607 report, with independent fixtures."""
import tempfile
import unittest
from datetime import date, timedelta

from library_app.cli import Application
from library_app.core import Library, LibraryError
from library_app.storage import CSVStorage, tables

DAY = date(2026, 10, 1)
ISBN = '9780000000019'


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.lib = Library()

    def prepare(self, copies=1):
        self.lib.add_book('B1', ISBN, 'Python Basics', 'A. Khan', 'Computing', copies)
        for key, name in [('M001', 'Alice'), ('M002', 'Ben'), ('M003', 'Chloe')]:
            self.lib.register_member(key, name)

    def request(self, member):
        return self.lib.borrow('B1', member, today=DAY)

    def test_01_store_records(self):
        self.prepare(2)
        b, = self.lib.search(isbn=ISBN)
        self.assertEqual((b.title, b.author, b.isbn, b.genre, b.available_copies, b.available),
                         ('Python Basics', 'A. Khan', ISBN, 'Computing', 2, True))
        m = self.lib.members()[0]
        self.assertEqual((m.member_id, m.name, m.fines_pence, self.lib.member_loans(m.member_id)),
                         ('M001', 'Alice', 0, []))

    def test_02_search_fields_and_combination(self):
        self.prepare()
        self.lib.add_book('B2', '9780000000026', 'Data Skills', 'A. Khan', 'Computing', 0)
        for criteria, expected in [
            ({'title': 'Python Basics'}, {'B1'}), ({'isbn': ISBN}, {'B1'}),
            ({'author': 'A. Khan'}, {'B1','B2'}), ({'genre': 'Computing'}, {'B1','B2'}),
            ({'availability': True}, {'B1'}), ({'genre': 'Computing', 'availability': True}, {'B1'})]:
            with self.subTest(criteria=criteria):
                if getattr(self, "trace_inputs", False):
                    print("Search input:", criteria)
                self.assertEqual({b.book_id for b in self.lib.search(**criteria)}, expected)

    def test_03_due_date_return_and_restart(self):
        self.prepare(2)
        with tempfile.TemporaryDirectory() as folder:
            store = CSVStorage(folder)
            store.acquire()
            try:
                store.save(self.lib)
                app = Application(store)
                app.change('borrow', 'B1', 'M001', 14, DAY)
                self.assertEqual(app.library.search(isbn=ISBN)[0].available_copies, 1)
                self.assertEqual(app.library.member_loans('M001')[0].book_id, 'B1')
                due = DAY + timedelta(days=14)
                app.change('return_book', 'B1', 'M001', due)
                lib = Application(CSVStorage(folder)).library
                self.assertEqual(lib.search(isbn=ISBN)[0].available_copies, 2)
                self.assertEqual(lib.member_loans('M001'), [])
                self.assertEqual(lib.history()[0].returned_on, due.isoformat())
                self.assertEqual(lib.members()[0].fines_pence, 0)
            finally:
                store.release()

    def test_04_duplicate_identifiers(self):
        self.prepare()
        before = tables(self.lib)
        with self.assertRaisesRegex(LibraryError, 'already exists'):
            self.lib.add_book('B2', ISBN, 'Other', 'A. Khan', 'Computing', 1)
        with self.assertRaisesRegex(LibraryError, 'already exists'):
            self.lib.register_member('M001', 'Other')
        self.assertEqual(tables(self.lib), before)

    def test_05_wrong_borrower(self):
        self.prepare()
        self.request('M001')
        before = tables(self.lib)
        with self.assertRaisesRegex(LibraryError, 'No matching active loan'):
            self.lib.return_book('B1','M002',DAY)
        self.assertEqual(tables(self.lib), before)
        self.assertEqual(self.lib.member_loans('M001')[0].book_id, 'B1')
        self.assertEqual(self.lib.books()[0].available_copies, 0)

    def test_06_last_copy(self):
        self.prepare()
        self.request('M001')
        self.assertEqual(self.request('M002'), ('queued', None))
        b, = self.lib.search(availability=False)
        self.assertEqual((b.isbn, b.available_copies, b.borrow_count), (ISBN, 0, 1))
        self.assertEqual(self.lib.waitlist('B1'), ['M002'])
        self.assertEqual(len(self.lib.history()), 1)

    def test_07_fifo_allocation(self):
        self.prepare()
        for m in ('M001', 'M002', 'M003'):
            self.request(m)
        self.lib.return_book('B1', 'M001', DAY)
        self.assertEqual(self.lib.history()[0].returned_on, DAY.isoformat())
        self.assertEqual(self.lib.member_loans('M002')[0].book_id, 'B1')
        self.assertEqual(self.lib.waitlist('B1'), ['M003'])
        b, = self.lib.books()
        self.assertEqual((b.available_copies, b.borrow_count), (0, 2))

    def test_08_duplicate_waitlist(self):
        self.prepare()
        for m in ('M001', 'M002', 'M003'):
            self.request(m)
        with self.assertRaisesRegex(LibraryError, 'already on'):
            self.request('M002')
        self.assertEqual(self.lib.waitlist('B1'), ['M002', 'M003'])

    def test_09_overdue_and_ranking(self):
        self.prepare()
        self.lib.add_book('B2', '1234', 'Data Skills', 'A. Khan', 'Computing', 1)
        for book_id in ('B1','B2','B1','B2'):
            self.lib.borrow(book_id, 'M001', today=DAY)
            self.lib.return_book(book_id, 'M001', DAY)
        self.assertEqual([b.book_id for b in self.lib.most_borrowed()], ['B2','B1'])
        self.request('M001')
        self.lib.return_book('B1','M001', DAY + timedelta(days=15))
        self.assertEqual(self.lib.members()[0].fines_pence, 50)
        self.assertEqual([(b.book_id,b.borrow_count) for b in self.lib.most_borrowed()],
                         [('B1',3), ('B2',2)])

    def test_10_large_catalogue(self):
        for i in range(10000):
            self.lib.add_book(str(i), str(1000000000000+i), f'Book {i}', 'Author', 'Genre', 1)
        b, = self.lib.search(isbn='1000000009999')
        self.assertEqual(b.title, 'Book 9999')
        self.assertEqual(self.lib.search(isbn='9999999999999'), [])
