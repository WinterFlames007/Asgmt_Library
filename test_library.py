"""Automated normal, erroneous, boundary and extreme tests.

Run: py -m unittest -v
The original CSVs are NEVER changed. Export and malformed-file tests use
isolated temporary directories. Date-sensitive tests use 14 December 2026.
"""
# Use Python's built-in modules to run tests, check files and simulate user input without installing any additional testing packages.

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

# Import the library operations and algorithms that need to be tested.
from library import (Library, CSVStorage, Book, Loan, isbn13, linear_search,
                     binary_search, merge_sort, loading_benchmark, isbn_benchmark,
                     search_benchmark, waitlist_benchmark, sorting_benchmark, sample_books)
from main import paginate, exit_library # These functions are imported separately so we can also test parts of the terminal interface without opening the main menu.

ROOT = Path(__file__).resolve().parent
TODAY = date(2026, 12, 14) #this date is used for all tests so that due dates and overdue fines are predictable and consistent.
A = "9780000000002"  # Python Foundations, three copies available. reuse the books from the original dataset so the tests have known starting values
B = "9780000000019"  # Data Structures, unavailable with a queue.
C = "9780000000026"  # Computer Networks, unavailable with another queue.
OVERDUE = "9780000000163"  # M007's overdue loan.
NEW = isbn13(978900000001)


# Take a digital fingerprint of each CSV file using SHA-256. Comparing the hashes before and after a test helps confirm that the original files have not been changed.
def fingerprints(folder):
    return {name: hashlib.sha256((folder / f"{name}.csv").read_bytes()).hexdigest()
            for name in CSVStorage.SCHEMAS}

    # Make sure all four CSV files have been loaded correctly, including the stock, loan and waitlist indexes.
class LibraryTests(unittest.TestCase):
    def setUp(self): #    # Start each test with a fresh copy of the original library in memory. Changes made by one test should not affect the next test.
        self.lib = CSVStorage.load(ROOT, TODAY)

    def test_initial_records_and_consistency(self):
        self.assertEqual((len(self.lib.books), len(self.lib.members), len(self.lib.loans)), (1000, 100, 500))
        self.assertEqual((len(self.lib.active_loans), len(self.lib.inactive_loans)), (100, 400))
        self.assertEqual(len(self.lib.loans_for("overdue")), 35)
        self.assertEqual((len(self.lib.waitlists), len(self.lib.waitlist_dates)), (15, 40))
        self.assertEqual(len(self.lib.indexes["availability"]["unavailable"]), 15)
        self.assertTrue(self.lib.validate()) #check that the data structures agree with each other after loading.
        self.assertFalse(self.lib.data_changed)

#this test is for comparint the indexed search results with the linear search results for all five fields and some multi-field queries.
    def test_all_five_search_fields_and_multi(self):
        queries = [{"isbn": A}, {"title": "PYTHON foundations"}, {"author": "Daniel Smith"},
                   {"genre": "computing"}, {"availability": "Unavailable"},
                   {"genre": "Computing", "availability": "Available"},
                   {"isbn": B, "availability": "available"}]
        #Run each search as a seperate subtest so it's is easier to see which one fails if there is a problem.
        for filters in queries:
            with self.subTest(filters=filters):
                indexed = self.lib.search(filters)
                linear = self.lib.linear_filter(filters)
                self.assertEqual({b.isbn for b in indexed}, {b.isbn for b in linear})
        self.assertEqual(self.lib.search({"isbn": A})[0].title, "Python Foundations")
        self.assertEqual(len(self.lib.search({"genre": "Computing"})), 200)
        self.assertEqual(self.lib.search({"isbn": "0000000000000"}), [])
        self.assertFalse(self.lib.data_changed)


#Try some invalid search parameters and confirm that they raise a ValueError and do not change the library.
    def test_invalid_search_parameters(self):
        for filters in ({}, {"title": ""}, {"isbn": "xyz"}, {"availability": "yes"}, {"year": 2026}):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                self.lib.search(filters)
        self.assertFalse(self.lib.data_changed)


#Add a new book and check that it can immediately be found through the search indexes.
    def test_add_book_and_copies_update_indexes(self):
        book = self.lib.add_book(NEW, "Testing Algorithms", "Test Author", "Computing", 2)
        self.assertIs(self.lib.search({"title": "testing algorithms"})[0], book)
        self.assertEqual(self.lib.add_copies(NEW, 3), []) #Adding three should give us five in total. No loans should be allocated because nobody is waiting for this new book.
        self.assertEqual((book.total_copies, book.available_copies), (5, 5))
        self.assertTrue(self.lib.data_changed)
        self.assertTrue(self.lib.validate())


#Borrow an availble book and return it to check that the stock, borrwing counter and loan history are updated correctly.
    def test_borrow_and_return(self):
        book = self.lib.books[A]
        before, count = book.available_copies, book.times_borrowed
        kind, loan = self.lib.borrow("M099", A)
        self.assertEqual(kind, "loan")
        self.assertEqual((book.available_copies, book.times_borrowed), (before - 1, count + 1))
        self.assertEqual(loan.due_date, TODAY + timedelta(days=14))  # Every new loan should have a 14-day borrowing period.
        returned, fine, allocated = self.lib.return_book("M099", A)
        self.assertEqual((returned.loan_id, returned.status, fine, allocated), (loan.loan_id, "Inactive", 0, []))
        self.assertEqual(book.available_copies, before)
        #the returned loan should move into the inactive set without being deleted from the loan history.
        self.assertIn(loan.loan_id, self.lib.inactive_loans)
        self.assertNotIn(loan.loan_id, self.lib.active_loans)
        self.assertEqual(len(self.lib.loans_for(member_id="M099")), 1)
        self.assertTrue(self.lib.validate())


# Borrow the last available copy and check that the book moves into the unavailalbe index, then becomes available again after returning.
    def test_last_copy_updates_availability(self):
        self.lib.add_book(NEW, "One Copy", "Test Author", "Computing", 1)
        self.lib.borrow("M099", NEW)
        self.assertEqual(self.lib.search({"isbn": NEW, "availability": "Available"}), [])
        self.assertEqual(len(self.lib.search({"isbn": NEW, "availability": "Unavailable"})), 1)
        self.lib.return_book("M099", NEW)
        self.assertEqual(len(self.lib.search({"isbn": NEW, "availability": "Available"})), 1)
        self.assertTrue(self.lib.validate())


#this functions checks that a returned book is given to the first waintin memeber and that the other members move forwar in the queue.
    def test_fifo_and_member_position(self):
        initial = self.lib.waitlists_for_member("M003")
        self.assertEqual([(isbn, pos) for isbn, pos, _, _ in initial], [(B, 2), (C, 5)])
        old_count = self.lib.books[B].times_borrowed
        old, fine, new = self.lib.return_book("M001", B) # Return this book shoul automatically serve M002, because they are at the front of the waiting deque.
        self.assertEqual(old.status, "Inactive")
        self.assertEqual(fine, 0)
        self.assertEqual([loan.member_id for loan in new], ["M002"])
        self.assertEqual(list(self.lib.waitlists[B]), ["M003", "M004"])
        self.assertEqual(self.lib.books[B].available_copies, 0)
        self.assertEqual(self.lib.books[B].times_borrowed, old_count + 1)
        self.assertEqual([(isbn, pos) for isbn, pos, _, _ in self.lib.waitlists_for_member("M003")], [(B, 1), (C, 5)])# the M003 should now move forward in Book B's queue, but their positions in Book c's queue must stay the same.
        self.assertNotIn((B, "M002"), self.lib.waitlist_dates)
        self.assertTrue(self.lib.validate())

    # Add enough copies to serve everyone waiting for the book. Check that they receive their copies in FIFO order and that the unused copy remains available.
    def test_add_copies_serves_all_waiters_in_order(self):
        allocations = self.lib.add_copies(B, 4)
        self.assertEqual([l.member_id for l in allocations], ["M002", "M003", "M004"])
        self.assertEqual(self.lib.books[B].available_copies, 1)
        self.assertNotIn(B, self.lib.waitlists) # Once everyone has received a copy, the empty queue and its related index entires should be removed.
        self.assertNotIn(B, self.lib.waitlist_members)
        self.assertNotIn(B, self.lib.member_waitlists["M003"])
        self.assertTrue(self.lib.validate())


    # A member can wait for different books at the same time, but they should not be able to join the same queue twice.
    def test_waitlist_join_and_duplicate_rejection(self):
        self.assertEqual(self.lib.borrow("M099", B), ("waitlist", 4))
        self.assertEqual(self.lib.borrow("M099", C), ("waitlist", 6))
        self.assertEqual(len(self.lib.waitlists_for_member("M099")), 2)
        with self.assertRaisesRegex(ValueError, "already waiting"): # Check that the duplicate request produces the expected error message.
            self.lib.borrow("M099", B)
        self.assertEqual(len(self.lib.waitlist_dates), 42)
        self.assertTrue(self.lib.validate())


#Try operations that should not be allowed and check thay they do not create extra records or leave the library in an invalid state.
    def test_invalid_operations_do_not_mutate(self):
        cases = [lambda: self.lib.add_book(A, "Duplicate", "Author", "Science", 2), #Store each invalid operation as a lambca so it only runs when the test checks for its expected error.
                 lambda: self.lib.add_book(NEW, "", "Author", "Science", 1),
                 lambda: self.lib.add_copies(A, 0), lambda: self.lib.add_copies(A, -5),
                 lambda: self.lib.borrow("M999", A), lambda: self.lib.borrow("M001", "0000000000000"),
                 lambda: self.lib.borrow("M001", B), lambda: self.lib.borrow("M002", B),
                 lambda: self.lib.return_book("M099", A), lambda: self.lib.generate_books(0, 1, 2)]
        before = (len(self.lib.books), len(self.lib.loans), len(self.lib.waitlist_dates)) # Keep the original record counts so they can be compared afterwards.
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                case()
        self.assertEqual(before, (len(self.lib.books), len(self.lib.loans), len(self.lib.waitlist_dates)))
        self.assertFalse(self.lib.data_changed)
        self.assertTrue(self.lib.validate())



# this functios checks that overdue fines are calculated correctly and only added to the member's outstanding balance when the book is returned.
    def test_overdue_fine_calculated_and_charged_once(self):
        member, _, _, accrued = self.lib.member_summary("M007")
        self.assertEqual((member.fines_pence, accrued), (200, 750))
        self.assertEqual(self.lib.member_summary("M007")[-1], 750)
        self.assertEqual(member.fines_pence, 200)  # Viewing never charges a fine.
        loan, fine, _ = self.lib.return_book("M007", OVERDUE)  # Returning the overdue book transfers the accrued fine into the member's outstanding balance.
        self.assertEqual((loan.status, fine, member.fines_pence), ("Inactive", 750, 950)) 
        self.assertEqual(self.lib.member_summary("M007")[-1], 0)
        with self.assertRaises(ValueError):
            self.lib.return_book("M007", OVERDUE) #this tries to return the same book again to make sure the members cannot be charged twidce for the same loan.
        self.assertEqual(member.fines_pence, 950)
        self.assertTrue(self.lib.validate())


 # Make sure a book returned on its due date is not treated as late. the book is still within their borrowing period should also have no overdue fine.
    def test_due_today_and_within_deadline(self):
        due_today = self.lib.loans_for("active", member_id="M015")[0]
        self.assertEqual((due_today.due_date, due_today.days_late(TODAY)), (TODAY, 0))
        self.assertEqual(self.lib.member_summary("M023")[-1], 0)
        _, fine, _ = self.lib.return_book("M015", due_today.isbn)
        self.assertEqual(fine, 0)


 # Check that loan history is ordered from newest to oldest and that the different filters return the correct loan records.
    def test_loan_order_and_history_filters(self):
        all_loans = self.lib.loans_for()
        dates = [l.borrowed_date for l in all_loans]
        self.assertEqual(dates, sorted(dates, reverse=True))  # Use Python's built-in sort as a reference to check the date ordering.
        self.assertTrue(all(l.status == "Inactive" for l in self.lib.loans_for("inactive")))
        self.assertTrue(all(l.member_id == "M003" for l in self.lib.loans_for(member_id="M003")))
        self.assertTrue(all(l.isbn == B for l in self.lib.loans_for(isbn=B)))
        self.assertTrue(any(l.borrowed_date.month == 11 for l in self.lib.loans_for("overdue")))



# Compare our Merge Sort results with Python's built-in sorting to make sure the algorithm produces the correct order.
    def test_merge_sort_and_rank_tie_break(self):
        records = list(self.lib.books.values())
        expected = sorted(records, key=lambda b: (-b.times_borrowed, b.isbn))
        self.assertEqual(self.lib.sorted_books("popularity"), expected)
        self.assertEqual(self.lib.sorted_books("title"), sorted(records, key=lambda b: (b.title.casefold(), b.isbn)))
        self.assertEqual(list(self.lib.books.values()), records)# Sorting the displayed records should not rearrange or modify the original catalogue dictionary.
        self.assertFalse(self.lib.data_changed)


#this function generates 100 extra and check that they are added to the catalogue with quantitite inside the requested range
#validate the library to check that its indexes remain consistent.
    def test_random_generation_and_index_consistency(self):
        self.assertEqual(self.lib.generate_books(100, 2, 4), 100)
        self.assertEqual(len(self.lib.books), 1100)
        self.assertTrue(all(2 <= b.total_copies <= 4 for b in list(self.lib.books.values())[-100:]))
        self.assertTrue(self.lib.validate())


#this test is for making several changes to the library, exporting them and reloading the saved data. it checks that the changes can be restored without touching the origian CSV's
    def test_export_reload_and_original_unchanged(self):
        before = fingerprints(ROOT)         # Save the original CSV fingerprints before making any changes.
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
        self.assertEqual(before, fingerprints(ROOT)) # It compares the original file hashes to check that exporting has not overwritten or changed the source files.


    # Create an incorrect copy of the book CSV to make sure duplicate ISBNs are rejected when loading records.
    def test_malformed_csv_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for name in CSVStorage.SCHEMAS: #Copy the source files first so the real datasets remain untouched.
                shutil.copy(ROOT / f"{name}.csv", folder)
            with (folder / "books.csv").open("a", newline="", encoding="utf-8") as file:
                csv.writer(file).writerow([A, "Duplicate", "Author", "Computing", 2])# Deliberately add a book with an ISBN that already exists.
            with self.assertRaisesRegex(ValueError, "ISBN already exists"):
                CSVStorage.load(folder, TODAY)



    # Run the performance experiments and make sure they return valid results without leaving the actual library changed or inconsistent.
    def test_benchmarks_do_not_change_library(self):
        self.assertEqual(set(loading_benchmark(sample_books(100))), {"List", "Dictionary", "Deque"})
        results, book = isbn_benchmark(list(self.lib.books.values()), B)
        self.assertEqual(book.isbn, B)
        self.assertTrue(all(v >= 0 for v in results.values()))
        results = search_benchmark(100)         # The synthetic dataset assigns Computing to every fifth book, so 100 records should give us 20 Computing matches.
        self.assertEqual(results["Genre matches"], 20)
        self.assertGreater(results["Multi matches"], 0)
        self.assertTrue(all(v >= 0 for v in waitlist_benchmark(100).values()))
        self.assertTrue(all(v >= 0 for v in sorting_benchmark(100).values()))
        self.assertFalse(self.lib.data_changed)  # Running benchmarks alone should not create unsaved library changes.
        self.assertTrue(self.lib.validate())



## These tests check behaviour at the limits of the application,
# including empty records, large datasets, large queues and menu navigation.
class BoundaryTests(unittest.TestCase):
    def test_empty_library_and_sort(self): # it starts with an empty library anc check that searching, sorting and viewing loans do not crash when there are no records.
        library = Library(TODAY)
        self.assertEqual(library.search({"genre": "Computing"}), [])
        self.assertEqual(library.sorted_books("title"), [])
        self.assertEqual(library.loans_for(), [])
        self.assertEqual(merge_sort([], lambda x: x), [])
        self.assertIsNone(linear_search([], A))
        self.assertIsNone(binary_search([], A))
        self.assertTrue(library.validate())


    # Compare linear and binary searching at different positions in the list, including an ISBN that does not exist.
    def test_search_first_last_missing(self):
        records = sample_books(1000)
        ordered = merge_sort(records, lambda b: b.isbn) # Binary search needs an ordered list, so sort the records by ISBN first.
        for target in (records[0].isbn, records[499].isbn, records[-1].isbn, "0000000000000"):
            self.assertEqual(linear_search(records, target), binary_search(ordered, target))


    # Create a much larger catalogue to check that searching, sorting and the data structures still work with more records.
    def test_extreme_catalogue_10000(self):
        library = Library(TODAY)
        library.generate_books(10000, 1, 5)
        last = next(reversed(library.books)) #this gets the last inserted ISBN from the dictionary without sorting or converting the whole catalogue into a list.
        self.assertEqual(library.search({"isbn": last})[0].isbn, last)
        self.assertEqual(len(library.sorted_books("title")), 10000)
        self.assertTrue(library.validate())


    # Test a book with a very large waiting queue to make sure the FIFO allocation still works when many members are waiting.
    def test_extreme_queue_1000(self):
        library = Library(TODAY)
        library.add_book(A, "Test", "Author", "Science", 1)
        library.add_member("BORROWER", "Borrower")
        library.borrow("BORROWER", A)
        for i in range(1000): # Create 1,000 members and add them to the waiting deque in a known order.
            member_id = f"T{i:04d}"
            library.add_member(member_id, member_id)
            library.borrow(member_id, A)
        _, _, allocation = library.return_book("BORROWER", A) #this returns only copies and check that the first waiting member receives it before anyone else.
        self.assertEqual(allocation[0].member_id, "T0000")
        self.assertEqual(library.waitlists_for_member("T0999")[0][1], 999)
        self.assertTrue(library.validate())


    # This functions simulate moving backwards and forwards through the pages without needing someone to enter the menu commands manually.
    def test_page_navigation(self):
        output = io.StringIO() #the string is for capturing the terminal output in memory so user can check what was displayed during the test.
        with patch("builtins.input", side_effect=["n", "b", "e"]), redirect_stdout(output): #the n, b, e is for the next, back, and  exit which happens automatically  to test the page navigation.
            paginate("PAGING TEST", ("Number",), [(i,) for i in range(1, 42)], (10,))
        text = output.getvalue()
        self.assertEqual(text.count("Showing records 1–20 of 41"), 2)
        self.assertIn("Showing records 21–40 of 41", text)
        self.assertIn("[B] Back", text)


# Check that a clean library exits normally and that the user can cancel an exit without losing their unsaved changes.
    def test_exit_cancel_and_clean_exit(self):
        library = Library(TODAY)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertTrue(exit_library(library))
            library.add_book(A, "Test", "Author", "Science", 1)
            with patch("builtins.input", return_value="3"): #this actions carries out the cancel simulation and ensures the application stayes open with its unsaved data still in memory.
                self.assertFalse(exit_library(library))
            self.assertTrue(library.data_changed)
            with patch("builtins.input", return_value="2"): #Simulate discarding the changes and exiting without exporting.
                self.assertTrue(exit_library(library))
        self.assertIn("Unsaved changes", output.getvalue())

#the conditions runs all the automated test when this file is executed directly, the verbosity 2 shows each test name and whether it passed or failed.
if __name__ == "__main__":
    unittest.main(verbosity=2)
