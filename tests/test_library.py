"""Behaviour, boundary, corrupted-input and persistence-failure checks."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from unittest.mock import patch
from library_app.core import Library, LibraryError
from library_app.cli import Application
from library_app.storage import CSVStorage, StorageError, tables, decode

TODAY = date(2026, 11, 18)


def fixture():
    lib = Library()
    lib.add_book('B1', '9780000000001', 'Python Basics', 'Alex', 'Computing', 1)
    for i in range(1, 5):
        lib.register_member(f'M{i}', f'Member {i}')
    return lib


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.lib = fixture()

    def test_all_search_fields(self):
        for field, value in [('book_id', 'b1'), ('isbn', '9780000000001'), ('title', 'PYTHON BASICS'),
                             ('author', 'alex'), ('genre', 'computing'), ('availability', 'TRUE')]:
            with self.subTest(field=field):
                self.assertEqual(self.lib.search(**{field: value})[0].book_id, 'B1')

    def test_search_multiple_and_missing(self):
        self.assertEqual(len(self.lib.search(author='alex', genre='computing')), 1)
        self.assertEqual(self.lib.search(author='other'), [])
        self.assertEqual(self.lib.search(author='alex', genre='history'), [])

    def test_invalid_search(self):
        for criteria in [{}, {'title': ''}, {'publisher': 'x'}, {'availability': 'maybe'}]:
            with self.subTest(criteria=criteria), self.assertRaises(LibraryError):
                self.lib.search(**criteria)

    def test_duplicate_book_identifiers(self):
        for book_id, isbn in [('b1', 'other'), ('B2', '9780000000001')]:
            with self.assertRaises(LibraryError):
                self.lib.add_book(book_id, isbn, 'Title', 'Author', 'Genre', 1)

    def test_bad_book_inputs(self):
        for copies in [-1, 1.5, True, 10**10]:
            with self.subTest(copies=copies), self.assertRaises(LibraryError):
                self.lib.add_book('B2', 'other', 'Title', 'Author', 'Genre', copies)
        with self.assertRaises(LibraryError):
            self.lib.add_book('B2', 'other', ' ', 'Author', 'Genre', 1)

    def test_member_validation(self):
        for member_id, name in [('M1', 'Duplicate'), ('', 'Name'), ('M5', '')]:
            with self.assertRaises(LibraryError):
                self.lib.register_member(member_id, name)

    def test_borrow_return(self):
        status, loan = self.lib.borrow('B1', 'M1', 7, TODAY)
        self.assertEqual(status, 'borrowed')
        self.assertEqual(loan.due_on, '2026-11-25')
        self.assertEqual(self.lib.search(availability='true'), [])
        fine, allocated = self.lib.return_book('B1', 'M1', TODAY + timedelta(days=7))
        self.assertEqual((fine, allocated), (0, []))
        self.assertEqual(len(self.lib.search(availability='true')), 1)
        self.assertEqual(self.lib.member_loans('M1'), [])
        self.assertEqual(self.lib.history()[0].returned_on, '2026-11-25')

    def test_duplicate_active_loan(self):
        self.lib.borrow('B1', 'M1', today=TODAY)
        with self.assertRaises(LibraryError):
            self.lib.borrow('B1', 'M1', today=TODAY)

    def test_bad_duration_and_unknown_ids(self):
        for days in [0, -1, 366, '7', True]:
            with self.assertRaises(LibraryError):
                self.lib.borrow('B1', 'M1', days, TODAY)
        for book_id, member_id in [('missing', 'M1'), ('B1', 'missing')]:
            with self.assertRaises(LibraryError):
                self.lib.borrow(book_id, member_id, today=TODAY)

    def test_fifo_automatic_return_allocation(self):
        self.lib.borrow('B1', 'M1', today=TODAY)
        for member in ['M2', 'M3']:
            self.assertEqual(self.lib.borrow('B1', member, today=TODAY)[0], 'queued')
        fine, allocated = self.lib.return_book('B1', 'M1', TODAY)
        self.assertEqual(allocated[0].member_id, 'M2')
        self.assertEqual(allocated[0].due_on, '2026-12-02')
        self.assertEqual(self.lib.waitlist('B1'), ['M3'])
        self.assertFalse(self.lib.books()[0].available)

    def test_duplicate_queue_and_cancel(self):
        self.lib.borrow('B1', 'M1', today=TODAY)
        self.lib.borrow('B1', 'M2', today=TODAY)
        with self.assertRaises(LibraryError):
            self.lib.borrow('B1', 'M2', today=TODAY)
        self.lib.cancel_waitlist('B1', 'M2')
        self.assertEqual(self.lib.waitlist('B1'), [])
        with self.assertRaises(LibraryError):
            self.lib.cancel_waitlist('B1', 'M2')

    def test_adding_stock_serves_multiple_waiters(self):
        self.lib.borrow('B1', 'M1', today=TODAY)
        for member in ['M2', 'M3', 'M4']:
            self.lib.borrow('B1', member, today=TODAY)
        allocated = self.lib.add_copies('B1', 2, TODAY)
        self.assertEqual([l.member_id for l in allocated], ['M2', 'M3'])
        self.assertEqual(self.lib.waitlist('B1'), ['M4'])
        self.assertEqual(self.lib.books()[0].total_copies, 3)

    def test_zero_stock_queue(self):
        self.lib.remove_copies('B1', 1)
        self.assertEqual(self.lib.borrow('B1', 'M1', today=TODAY)[0], 'queued')
        self.assertEqual(self.lib.add_copies('B1', 1, TODAY)[0].member_id, 'M1')

    def test_invalid_copy_operations(self):
        for method in [self.lib.add_copies, self.lib.remove_copies]:
            for amount in [-100, 0]:
                with self.assertRaises(LibraryError):
                    method('B1', amount)
        with self.assertRaises(LibraryError):
            self.lib.remove_copies('B1', 2)
        self.lib.borrow('B1', 'M1', today=TODAY)
        with self.assertRaises(LibraryError):
            self.lib.remove_copies('B1', 1)

    def test_late_fine_and_payment(self):
        self.lib.borrow('B1', 'M1', 7, TODAY)
        fine, _ = self.lib.return_book('B1', 'M1', TODAY + timedelta(days=10))
        self.assertEqual(fine, 150)
        self.assertEqual(self.lib.pay_fine('M1', 50), 100)
        self.assertEqual(self.lib.history()[0].fine_pence, 150)
        for payment in [0, -1, 101]:
            with self.assertRaises(LibraryError):
                self.lib.pay_fine('M1', payment)
        self.assertEqual(self.lib.pay_fine('M1', 100), 0)

    def test_return_without_loan_and_twice(self):
        with self.assertRaises(LibraryError):
            self.lib.return_book('B1', 'M1', TODAY)
        self.lib.borrow('B1', 'M1', today=TODAY)
        with self.assertRaises(LibraryError):
            self.lib.return_book('B1', 'M1', TODAY - timedelta(days=1))
        self.lib.return_book('B1', 'M1', TODAY)
        with self.assertRaises(LibraryError):
            self.lib.return_book('B1', 'M1', TODAY)

    def test_deletion_protects_history(self):
        self.lib.borrow('B1', 'M1', today=TODAY)
        for completed in [False, True]:
            if completed:
                self.lib.return_book('B1', 'M1', TODAY)
            with self.assertRaises(LibraryError):
                self.lib.delete_book('B1')
            with self.assertRaises(LibraryError):
                self.lib.delete_member('M1')

    def test_deletion_protects_queue(self):
        self.lib.remove_copies('B1', 1)
        self.lib.borrow('B1', 'M1', today=TODAY)
        with self.assertRaises(LibraryError):
            self.lib.delete_book('B1')
        with self.assertRaises(LibraryError):
            self.lib.delete_member('M1')

    def test_delete_unused_records(self):
        self.lib.delete_book('B1'); self.lib.delete_member('M1')
        self.assertEqual(self.lib.books(), [])
        self.assertEqual(len(self.lib.members()), 3)

    def test_ranking_and_repeat_borrowing(self):
        self.lib.add_book('B2', 'isbn2', 'Second', 'Alex', 'Computing', 1)
        self.lib.borrow('B1', 'M1', today=TODAY)
        self.lib.return_book('B1', 'M1', TODAY)
        self.lib.borrow('B1', 'M1', today=TODAY)
        self.assertEqual([b.borrow_count for b in self.lib.most_borrowed()], [2, 0])
        self.assertEqual(len(self.lib.most_borrowed(1)), 1)
        self.assertEqual(Library().most_borrowed(), [])

    def test_queries_are_detached(self):
        self.lib.books()[0].title = 'Corrupted'
        self.assertEqual(self.lib.search(title='Python Basics')[0].title, 'Python Basics')

    def test_empty_library_and_large_limit(self):
        self.assertEqual(Library().books(), [])
        self.assertEqual(Library().search(title='none'), [])
        self.assertEqual(len(self.lib.most_borrowed(1000)), 1)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = CSVStorage(self.temp.name)
        self.store.acquire(); self.addCleanup(self.store.release)
        self.lib = fixture()
        self.store.save(self.lib)

    def test_roundtrip_preserves_queues_and_history(self):
        self.lib.borrow('B1', 'M1', 1, TODAY)
        self.lib.borrow('B1', 'M2', today=TODAY)
        self.lib.borrow('B1', 'M3', today=TODAY)
        self.lib.return_book('B1', 'M1', TODAY + timedelta(days=3))
        self.lib.pay_fine('M1', 100)
        self.store.save(self.lib)
        self.assertEqual(tables(self.store.load()), tables(self.lib))

    def test_search_prompts_and_combined_mode(self):
        app = Application(self.store)
        for answers, expected_prompts in [
                (['1', 'B1'], ['Enter book ID: ']),
                (['7', 'genre', 'Computing', 'availability', 'yes', ''],
                 ['Enter genre: ', 'Available? (yes/no): '])]:
            with patch('builtins.input', side_effect=answers) as reader, redirect_stdout(io.StringIO()) as output:
                app.dispatch('2')
            prompts = [call.args[0] for call in reader.call_args_list]
            for prompt in expected_prompts:
                self.assertIn(prompt, prompts)
            self.assertIn('1 matching book(s)', output.getvalue())
            self.assertIn('Python Basics', output.getvalue())

    def test_search_leaves_current_snapshot_unchanged(self):
        app = Application(self.store)
        before = self.store.current_folder()
        with patch('builtins.input', side_effect=['isbn', '9780000000001', '']), redirect_stdout(io.StringIO()):
            app.dispatch('2')
        self.assertEqual(self.store.current_folder(), before)

    def test_missing_file_is_not_silently_recreated(self):
        (self.store.current_folder() / 'Loans.csv').unlink()
        with self.assertRaises(StorageError):
            self.store.load()

    def test_bad_header(self):
        (self.store.current_folder() / 'Books.csv').write_text('wrong,header\n')
        with self.assertRaises(StorageError):
            self.store.load()

    def test_invalid_number(self):
        p = self.store.current_folder() / 'Books.csv'
        p.write_text(p.read_text().replace(',1,1,0,', ',oops,1,0,'))
        with self.assertRaises(StorageError):
            self.store.load()

    def test_invalid_pointer(self):
        (self.store.root / 'CURRENT').write_text('../bad')
        with self.assertRaises(StorageError):
            self.store.load()

    def test_second_writer_rejected(self):
        with self.assertRaises(StorageError):
            CSVStorage(self.temp.name).acquire()

    def test_save_requires_lock(self):
        with self.assertRaises(StorageError):
            CSVStorage(self.temp.name).save(self.lib)

    def test_atomic_failure_retains_previous_state(self):
        before = tables(self.store.load())
        self.lib.borrow('B1', 'M1', today=TODAY)
        with patch('library_app.storage.os.replace', side_effect=OSError('simulated disk failure')):
            with self.assertRaises(StorageError):
                self.store.save(self.lib)
        self.assertEqual(tables(self.store.load()), before)

    def test_failed_application_save_does_not_change_memory(self):
        app = Application(self.store)
        with patch.object(self.store, 'save', side_effect=StorageError('simulated failure')):
            with self.assertRaises(StorageError):
                app.change('borrow', 'B1', 'M1')
        self.assertEqual(app.library.history(), [])
        self.assertTrue(app.library.books()[0].available)

    def test_bad_relationships_and_counts(self):
        data = tables(self.lib)
        data['Books.csv'][0]['available_copies'] = 0
        with self.assertRaises(LibraryError):
            decode(data)
        data = tables(self.lib)
        data['Waitlists.csv'] = [dict(book_id='missing', position=1, member_id='M1')]
        with self.assertRaises(LibraryError):
            decode(data)

    def test_unicode_and_csv_commas(self):
        self.lib.add_book('B2', 'isbn2', 'Café, Python', 'Chloë', 'Études', 0)
        self.store.save(self.lib)
        self.assertEqual(self.store.load().search(title='café, python')[0].author, 'Chloë')

    def test_cli_invalid_input_then_exit(self):
        app = Application(self.store)
        with patch('builtins.input', side_effect=['nonsense', '0']), redirect_stdout(io.StringIO()) as out:
            app.run()
        self.assertIn('Error:', out.getvalue())
        self.assertIn('Goodbye', out.getvalue())

    def test_cli_invalid_money(self):
        app = Application(self.store)
        for value in ['NaN', 'Infinity', '1.001', '-1', 'abc']:
            with self.subTest(value=value), patch('builtins.input', side_effect=['M1', value]), self.assertRaises(LibraryError):
                app.dispatch('14')


if __name__ == '__main__':
    unittest.main()
