"""Automated normal, erroneous, boundary and extreme tests.

Run: py -m unittest -v
The original CSVs are NEVER changed. Export and malformed-file tests use
isolated temporary directories. Date-sensitive tests use 14 December 2026.
"""
import csv
import hashlib
import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from library import (Library, CSVStorage, Book, Loan, isbn13, linear_search,
                     binary_search, merge_sort, loading_benchmark, isbn_benchmark,
                     search_benchmark, waitlist_benchmark, sorting_benchmark, sample_books)
from main import paginate, exit_library

ROOT = Path(__file__).resolve().parent
TODAY = date(2026, 12, 14)
A = "9780000000002"  # Python Foundations, three copies available.
B = "9780000000019"  # Data Structures, unavailable with a queue.
C = "9780000000026"  # Computer Networks, unavailable with another queue.
OVERDUE = "9780000000163"  # M007's overdue loan.
NEW = isbn13(978900000001)


def fingerprints(folder):
    return {name: hashlib.sha256((folder / f"{name}.csv").read_bytes()).hexdigest()
            for name in CSVStorage.SCHEMAS}


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.lib = CSVStorage.load(ROOT, TODAY)

    def test_initial_records_and_consistency(self):
        self.assertEqual((len(self.lib.books), len(self.lib.members), len(self.lib.loans)), (1000, 100, 500))
        self.assertEqual((len(self.lib.active_loans), len(self.lib.inactive_loans)), (100, 400))
        self.assertEqual(len(self.lib.loans_for("overdue")), 35)
        self.assertEqual((len(self.lib.waitlists), len(self.lib.waitlist_dates)), (15, 40))
        self.assertEqual(len(self.lib.indexes["availability"]["unavailable"]), 15)
        self.assertTrue(self.lib.validate())
        self.assertFalse(self.lib.data_changed)

    def test_all_five_search_fields_and_multi(self):
        queries = [{"isbn": A}, {"title": "PYTHON foundations"}, {"author": "Daniel Smith"},
                   {"genre": "computing"}, {"availability": "Unavailable"},
                   {"genre": "Computing", "availability": "Available"},
                   {"isbn": B, "availability": "available"}]
        for filters in queries:
            with self.subTest(filters=filters):
                indexed = self.lib.search(filters)
                linear = self.lib.linear_filter(filters)
                self.assertEqual({b.isbn for b in indexed}, {b.isbn for b in linear})
        self.assertEqual(self.lib.search({"isbn": A})[0].title, "Python Foundations")
        self.assertEqual(len(self.lib.search({"genre": "Computing"})), 200)
        self.assertEqual(self.lib.search({"isbn": "0000000000000"}), [])
        self.assertFalse(self.lib.data_changed)

    def test_invalid_search_parameters(self):
        for filters in ({}, {"title": ""}, {"isbn": "xyz"}, {"availability": "yes"}, {"year": 2026}):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                self.lib.search(filters)
        self.assertFalse(self.lib.data_changed)

    def test_add_book_and_copies_update_indexes(self):
        book = self.lib.add_book(NEW, "Testing Algorithms", "Test Author", "Computing", 2)
        self.assertIs(self.lib.search({"title": "testing algorithms"})[0], book)
        self.assertEqual(self.lib.add_copies(NEW, 3), [])
        self.assertEqual((book.total_copies, book.available_copies), (5, 5))
        self.assertTrue(self.lib.data_changed)
        self.assertTrue(self.lib.validate())

    def test_borrow_and_return(self):
        book = self.lib.books[A]
        before, count = book.available_copies, book.times_borrowed
        kind, loan = self.lib.borrow("M099", A)
        self.assertEqual(kind, "loan")
        self.assertEqual((book.available_copies, book.times_borrowed), (before - 1, count + 1))
        self.assertEqual(loan.due_date, TODAY + timedelta(days=14))
        returned, fine, allocated = self.lib.return_book("M099", A)
        self.assertEqual((returned.loan_id, returned.status, fine, allocated), (loan.loan_id, "Inactive", 0, []))
        self.assertEqual(book.available_copies, before)
        self.assertIn(loan.loan_id, self.lib.inactive_loans)
        self.assertNotIn(loan.loan_id, self.lib.active_loans)
        self.assertEqual(len(self.lib.loans_for(member_id="M099")), 1)
        self.assertTrue(self.lib.validate())

    def test_last_copy_updates_availability(self):
        self.lib.add_book(NEW, "One Copy", "Test Author", "Computing", 1)
        self.lib.borrow("M099", NEW)
        self.assertEqual(self.lib.search({"isbn": NEW, "availability": "Available"}), [])
        self.assertEqual(len(self.lib.search({"isbn": NEW, "availability": "Unavailable"})), 1)
        self.lib.return_book("M099", NEW)
        self.assertEqual(len(self.lib.search({"isbn": NEW, "availability": "Available"})), 1)
        self.assertTrue(self.lib.validate())

    def test_fifo_and_member_position(self):
        initial = self.lib.waitlists_for_member("M003")
        self.assertEqual([(isbn, pos) for isbn, pos, _, _ in initial], [(B, 2), (C, 5)])
        old_count = self.lib.books[B].times_borrowed
        old, fine, new = self.lib.return_book("M001", B)
        self.assertEqual(old.status, "Inactive")
        self.assertEqual(fine, 0)
        self.assertEqual([loan.member_id for loan in new], ["M002"])
        self.assertEqual(list(self.lib.waitlists[B]), ["M003", "M004"])
        self.assertEqual(self.lib.books[B].available_copies, 0)
        self.assertEqual(self.lib.books[B].times_borrowed, old_count + 1)
        self.assertEqual([(isbn, pos) for isbn, pos, _, _ in self.lib.waitlists_for_member("M003")], [(B, 1), (C, 5)])
        self.assertNotIn((B, "M002"), self.lib.waitlist_dates)
        self.assertTrue(self.lib.validate())

    def test_add_copies_serves_all_waiters_in_order(self):
        allocations = self.lib.add_copies(B, 4)
        self.assertEqual([l.member_id for l in allocations], ["M002", "M003", "M004"])
        self.assertEqual(self.lib.books[B].available_copies, 1)
        self.assertNotIn(B, self.lib.waitlists)
        self.assertNotIn(B, self.lib.waitlist_members)
        self.assertNotIn(B, self.lib.member_waitlists["M003"])
        self.assertTrue(self.lib.validate())

    def test_waitlist_join_and_duplicate_rejection(self):
        self.assertEqual(self.lib.borrow("M099", B), ("waitlist", 4))
        self.assertEqual(self.lib.borrow("M099", C), ("waitlist", 6))
        self.assertEqual(len(self.lib.waitlists_for_member("M099")), 2)
        with self.assertRaisesRegex(ValueError, "already waiting"):
            self.lib.borrow("M099", B)
        self.assertEqual(len(self.lib.waitlist_dates), 42)
        self.assertTrue(self.lib.validate())

    def test_invalid_operations_do_not_mutate(self):
        cases = [lambda: self.lib.add_book(A, "Duplicate", "Author", "Science", 2),
                 lambda: self.lib.add_book(NEW, "", "Author", "Science", 1),
                 lambda: self.lib.add_copies(A, 0), lambda: self.lib.add_copies(A, -5),
                 lambda: self.lib.borrow("M999", A), lambda: self.lib.borrow("M001", "0000000000000"),
                 lambda: self.lib.borrow("M001", B), lambda: self.lib.borrow("M002", B),
                 lambda: self.lib.return_book("M099", A), lambda: self.lib.generate_books(0, 1, 2)]
        before = (len(self.lib.books), len(self.lib.loans), len(self.lib.waitlist_dates))
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                case()
        self.assertEqual(before, (len(self.lib.books), len(self.lib.loans), len(self.lib.waitlist_dates)))
        self.assertFalse(self.lib.data_changed)
        self.assertTrue(self.lib.validate())

    def test_overdue_fine_calculated_and_charged_once(self):
        member, _, _, accrued = self.lib.member_summary("M007")
        self.assertEqual((member.fines_pence, accrued), (200, 750))
        self.assertEqual(self.lib.member_summary("M007")[-1], 750)
        self.assertEqual(member.fines_pence, 200)  # Viewing never charges a fine.
        loan, fine, _ = self.lib.return_book("M007", OVERDUE)
        self.assertEqual((loan.status, fine, member.fines_pence), ("Inactive", 750, 950))
        self.assertEqual(self.lib.member_summary("M007")[-1], 0)
        with self.assertRaises(ValueError):
            self.lib.return_book("M007", OVERDUE)
        self.assertEqual(member.fines_pence, 950)
        self.assertTrue(self.lib.validate())

    def test_due_today_and_within_deadline(self):
        due_today = self.lib.loans_for("active", member_id="M015")[0]
        self.assertEqual((due_today.due_date, due_today.days_late(TODAY)), (TODAY, 0))
        self.assertEqual(self.lib.member_summary("M023")[-1], 0)
        _, fine, _ = self.lib.return_book("M015", due_today.isbn)
        self.assertEqual(fine, 0)

    def test_loan_order_and_history_filters(self):
        all_loans = self.lib.loans_for()
        dates = [l.borrowed_date for l in all_loans]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertTrue(all(l.status == "Inactive" for l in self.lib.loans_for("inactive")))
        self.assertTrue(all(l.member_id == "M003" for l in self.lib.loans_for(member_id="M003")))
        self.assertTrue(all(l.isbn == B for l in self.lib.loans_for(isbn=B)))
        self.assertTrue(any(l.borrowed_date.month == 11 for l in self.lib.loans_for("overdue")))

    def test_merge_sort_and_rank_tie_break(self):
        records = list(self.lib.books.values())
        expected = sorted(records, key=lambda b: (-b.times_borrowed, b.isbn))
        self.assertEqual(self.lib.sorted_books("popularity"), expected)
        self.assertEqual(self.lib.sorted_books("title"), sorted(records, key=lambda b: (b.title.casefold(), b.isbn)))
        self.assertEqual(list(self.lib.books.values()), records)
        self.assertFalse(self.lib.data_changed)

    def test_random_generation_and_index_consistency(self):
        self.assertEqual(self.lib.generate_books(100, 2, 4), 100)
        self.assertEqual(len(self.lib.books), 1100)
        self.assertTrue(all(2 <= b.total_copies <= 4 for b in list(self.lib.books.values())[-100:]))
        self.assertTrue(self.lib.validate())

    def test_export_reload_and_original_unchanged(self):
        before = fingerprints(ROOT)
        self.lib.return_book("M001", B)
        self.lib.return_book("M007", OVERDUE)
        self.lib.add_book(NEW, "Export Test", "Author", "Computing", 2)
        self.lib.borrow("M100", NEW)
        self.lib.borrow("M099", C)
        with tempfile.TemporaryDirectory() as folder:
            path = CSVStorage.export(self.lib, Path(folder) / "exports")
            self.assertEqual(set(p.name for p in path.iterdir()), {f"{n}.csv" for n in CSVStorage.SCHEMAS})
            restored = CSVStorage.load(path, TODAY)
            self.assertEqual(restored.books, self.lib.books)
            self.assertEqual(restored.members, self.lib.members)
            self.assertEqual(restored.loans, self.lib.loans)
            self.assertEqual(restored.waitlists, self.lib.waitlists)
            self.assertEqual(restored.waitlist_dates, self.lib.waitlist_dates)
            self.assertTrue(restored.validate())
            self.assertFalse(restored.data_changed)
            self.assertFalse(self.lib.data_changed)
        self.assertEqual(before, fingerprints(ROOT))

    def test_malformed_csv_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for name in CSVStorage.SCHEMAS:
                shutil.copy(ROOT / f"{name}.csv", folder)
            with (folder / "books.csv").open("a", newline="", encoding="utf-8") as file:
                csv.writer(file).writerow([A, "Duplicate", "Author", "Computing", 2])
            with self.assertRaisesRegex(ValueError, "ISBN already exists"):
                CSVStorage.load(folder, TODAY)

    def test_benchmarks_do_not_change_library(self):
        self.assertEqual(set(loading_benchmark(sample_books(100))), {"List", "Dictionary", "Deque"})
        results, book = isbn_benchmark(list(self.lib.books.values()), B)
        self.assertEqual(book.isbn, B)
        self.assertTrue(all(v >= 0 for v in results.values()))
        results = search_benchmark(100)
        self.assertEqual(results["Genre matches"], 20)
        self.assertGreater(results["Multi matches"], 0)
        self.assertTrue(all(v >= 0 for v in waitlist_benchmark(100).values()))
        self.assertTrue(all(v >= 0 for v in sorting_benchmark(100).values()))
        self.assertFalse(self.lib.data_changed)
        self.assertTrue(self.lib.validate())


class BoundaryTests(unittest.TestCase):
    def test_empty_library_and_sort(self):
        library = Library(TODAY)
        self.assertEqual(library.search({"genre": "Computing"}), [])
        self.assertEqual(library.sorted_books("title"), [])
        self.assertEqual(library.loans_for(), [])
        self.assertEqual(merge_sort([], lambda x: x), [])
        self.assertIsNone(linear_search([], A))
        self.assertIsNone(binary_search([], A))
        self.assertTrue(library.validate())

    def test_search_first_last_missing(self):
        records = sample_books(1000)
        ordered = merge_sort(records, lambda b: b.isbn)
        for target in (records[0].isbn, records[499].isbn, records[-1].isbn, "0000000000000"):
            self.assertEqual(linear_search(records, target), binary_search(ordered, target))

    def test_extreme_catalogue_10000(self):
        library = Library(TODAY)
        library.generate_books(10000, 1, 5)
        last = next(reversed(library.books))
        self.assertEqual(library.search({"isbn": last})[0].isbn, last)
        self.assertEqual(len(library.sorted_books("title")), 10000)
        self.assertTrue(library.validate())

    def test_extreme_queue_1000(self):
        library = Library(TODAY)
        library.add_book(A, "Test", "Author", "Science", 1)
        library.add_member("BORROWER", "Borrower")
        library.borrow("BORROWER", A)
        for i in range(1000):
            member_id = f"T{i:04d}"
            library.add_member(member_id, member_id)
            library.borrow(member_id, A)
        _, _, allocation = library.return_book("BORROWER", A)
        self.assertEqual(allocation[0].member_id, "T0000")
        self.assertEqual(library.waitlists_for_member("T0999")[0][1], 999)
        self.assertTrue(library.validate())

    def test_page_navigation(self):
        output = io.StringIO()
        with patch("builtins.input", side_effect=["n", "b", "e"]), redirect_stdout(output):
            paginate("PAGING TEST", ("Number",), [(i,) for i in range(1, 42)], (10,))
        text = output.getvalue()
        self.assertEqual(text.count("Showing records 1–20 of 41"), 2)
        self.assertIn("Showing records 21–40 of 41", text)
        self.assertIn("[B] Back", text)

    def test_exit_cancel_and_clean_exit(self):
        library = Library(TODAY)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertTrue(exit_library(library))
            library.add_book(A, "Test", "Author", "Science", 1)
            with patch("builtins.input", return_value="3"):
                self.assertFalse(exit_library(library))
            self.assertTrue(library.data_changed)
            with patch("builtins.input", return_value="2"):
                self.assertTrue(exit_library(library))
        self.assertIn("Unsaved changes", output.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
