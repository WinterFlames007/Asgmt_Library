# NCL-Coll Library — CMP607 Data Structures and Algorithms

A Python terminal application for Newcastle College's library scenario. The prototype demonstrates book and member management, searching, borrowing, returning, FIFO waitlists, fines, borrowing analytics and the performance of in-memory data structures and algorithms.

## Contents

- [Run the application](#1-run-the-application)
- [Project structure](#2-project-structure)
- [Technical design](#3-technical-design)
- [Library operations](#4-library-operations)
- [Performance evaluation and Big-O](#5-performance-evaluation-and-big-o)
- [Automated testing](#6-automated-testing)
- [Requirements](#7-requirements)
- [Test plan and evidence](#8-test-plan-and-evidence)

## 1. Run the application

**Requirements:** Python 3.10 or later, a terminal (e.g. VS Code), and the four supplied CSV files. The application uses Python's standard library; no `pip install`, external database or server is needed.

1. Download or clone the repository (or extract the project ZIP).
2. Open the `NCL-Coll-Library` folder in VS Code and select **Terminal → New Terminal**. Make sure the terminal is in the folder containing `main.py`.
3. Check that Python is available:

   ```powershell
   py --version
   ```

4. Start the application:

   ```powershell
   py main.py
   ```

5. Enter `1` to load the original CSV data or `2` to reload a previously exported session. Enter a menu number to perform an operation.
6. For tables, use `N` (next page), `B` (back) and `E` (exit to the parent menu). Use `0` to leave submenus or exit the application from the main menu.

On Linux/macOS, use `python3` instead of `py` in the commands.

**Repeatable demonstration:** To reproduce the initial loan dates and fine amounts used in the test plan, start with:

```powershell
py main.py --as-of 2026-12-14
```

Select `1`. Without `--as-of`, the application uses the computer's current date, so overdue counts and fines can differ. The initial dataset has 1,000 unique titles, 100 members, 500 loans (100 active and 400 inactive), 15 unavailable titles and 40 current waiting requests across 15 books. On 14 December 2026, 35 active loans are overdue. All records are synthetic demonstration data.

## 2. Project structure

```text
NCL-Coll-Library/
├── main.py
├── library.py
├── test_library.py
├── README.md
├── books.csv
├── members.csv
├── loans.csv
├── waitlists.csv
├── docs/
│   ├── diagrams/
│   │   ├── UML_class_diagram.png
│   │   └── system_architecture.png
│   ├── performance/
│   │   ├── NCL-actual-ISBN-search.png
│   │   └── benchmark_results.csv
│   └── testing/
│       ├── Automated_test.png
│       ├── test1a.png
│       ├── test1b.png
│       ├── ...
│       └── test30a.png
├── exports/                 # Created when a library session is exported
└── performance_results/     # Created when benchmark results are exported
```

| File | Responsibility |
| --- | --- |
| `main.py` | Terminal interface, menus, pagination and performance menu. |
| `library.py` | Record classes, library operations, CSVStorage, data structures, algorithms and benchmark functions. |
| `test_library.py` | Automated functional, validation and boundary tests. |
| `books.csv` | ISBN, title, author, genre and total copies. |
| `members.csv` | Member ID, name and outstanding fines. |
| `loans.csv` | Active and inactive loan history, newest borrowed dates first. |
| `waitlists.csv` | Current waiting requests and FIFO positions only. |

The `docs` folder contains documentation evidence; the application does not need it to run. `docs/performance/benchmark_results.csv` is the archived assessment benchmark. New benchmark runs are exported separately to `performance_results/` and do not overwrite that evidence.

## 3. Technical design

### UML class diagram

![UML class diagram](docs/diagrams/UML_class_diagram.png)

The `Book`, `Member` and `Loan` classes represent records. `Library` manages dictionaries, sets, secondary indexes and FIFO queues, while `CSVStorage` handles file loading and export. `PerformanceMenu` coordinates isolated performance experiments. In the diagram, `1` means exactly one and `0..*` means zero or many: each loan refers to one book and one member, while either can have many loans. The diagram presents selected attributes and methods, rather than every implementation detail.

### System architecture and data flow

![System architecture and data flow](docs/diagrams/system_architecture.png)

The four source CSV files are read at startup. Records are validated and organised into in-memory structures. Availability and borrowing counts are derived from loan records, and member borrowing information comes from active loans. The terminal interface calls `Library` methods; searches, stock updates, loans, fines and queues are processed in memory. Dates are stored in ISO format in CSV and displayed as `DD/MM/YYYY` in the terminal.

**Saving and restoring:** Original files remain unchanged. When main menu `0` is selected after a successful change, choose `1` to export and exit, `2` to discard and exit or `3` to cancel. Export creates four CSVs in a new `exports/<timestamp>/` folder. On the next startup, option `2` reloads a completed export. Inactive loans remain in history; fulfilled waitlist entries are removed. Benchmarking does not mark the library as changed.

## 4. Library operations

| Menu | Function | Data structure or algorithm |
| --- | --- | --- |
| 1 | View books (20 records per page) | Book dictionary |
| 2 | View all members or search by Member ID | Member dictionary and loan indexes |
| 3 | Search by ISBN, title, author, genre, availability or multiple fields | Hash lookup, secondary indexes, set intersection |
| 4 | Add a new book | Dictionary and index insertion |
| 5 | Add copies and serve waiting members | Stock update and FIFO deque |
| 6 | Borrow a book or join its waitlist | Loan dictionary, active-loan index, deque and set |
| 7 | Return a book, charge late fines and serve next waiter | Loan update and FIFO allocation |
| 8 | View all, active, inactive, overdue or filtered loan history | Loan indexes and Merge Sort |
| 9 | View waitlists by book or member | Deque, membership set and reverse index |
| 10 | View most borrowed books | Borrowing counters and Merge Sort |
| 11 | Inspect in-memory structures | Dictionary, set, deque and temporary lists |
| 12 | Sort books by title, author, ISBN, availability or popularity | Merge Sort |
| 13 | Generate extra books in the live catalogue | Unique ISBNs and index updates |
| 14 | Compare data structure construction times | List, dictionary and deque |
| 15 | Compare searching algorithms | Linear, binary, hash and indexed searches |
| 16 | Compare queue operations | List and deque |
| 17 | Compare ranking performance across input sizes | Merge Sort |
| 0 | Exit and optionally export changes | CSVStorage |

Text searches use exact, case-insensitive matching; multiple filters are combined with AND. A member may borrow different titles and join multiple waiting queues, but cannot hold two active loans for the same ISBN or join the same queue twice. A return updates its loan to Inactive, and the next waiting member receives the copy automatically where applicable.

The prototype uses a 14-day loan period and a £0.50 daily overdue fine, with no charge on the due date. Accrued fines on active overdue loans are calculated when viewed; returning the book transfers the fine into the outstanding balance once. These are demonstration rules, not official library policies.

## 5. Performance evaluation and Big-O

### Running the benchmarks

1. From the main menu, select `14` (loading), `15` (searching), `16` (waitlists) or `17` (sorting).
2. Enter `100`, `1000`, `10000` and `100000` individually. Previous measurements remain visible within the session.
3. Press `0` to return to the main menu before starting the next experiment.
4. Press `S` in a performance submenu to save the collected benchmark results into `performance_results/`.

Option `C` in menu 14 compares containers using the current catalogue; option `C` in menu 15 compares methods for a chosen ISBN in that catalogue. Menu 13, unlike the synthetic benchmarks, actually adds records to the session's library.

The benchmarks measure median execution time per operation over seven samples using `time.perf_counter_ns()`. Fast operations are repeated in batches. Terminal output, data generation and relevant setup are excluded from the measured operation. Binary search preparation (sorting) is reported separately; startup CSV parsing, index construction and validation are measured separately from container benchmarks. Times vary with hardware and runtime conditions.

### Complexity and measured results

Here, N is the number of book records, R is the number of matching results, W is the size of a waiting queue and L is the number of loan records. Complexity describes growth, not a fixed runtime.

| Operation | Time complexity | Why it is used |
| --- | --- | --- |
| Dictionary lookup | Average O(1), worst O(N) for N entries | Direct retrieval using unique ISBN or ID; hashing collisions can affect performance. |
| Linear search | O(N) worst case | Reference comparison; scans records sequentially. |
| Binary search | O(log N) worst case | Efficient comparison on an already sorted list; sorting preparation is O(N log N). |
| Indexed field search | Average O(1 + R) | Retrieves matching records using dictionary/set indexes, excluding result sorting and display. |
| Multiple filters | Depends on intersected set sizes and R | Intersects ISBN sets rather than scanning the whole catalogue. |
| Deque append and front removal | O(1) | Efficient FIFO waiting queues. |
| List front removal | O(W) | Removing the first entry shifts remaining references. |
| Merge Sort | O(N log N) time, O(N) auxiliary space | Sorts and ranks books; also reused for loan history. |
| Borrowing counter update | Average O(1) | Avoids rescanning historical loans for popularity rankings. |

Secondary book indexes require O(N) extra storage for a fixed number of indexed fields. Overall record storage grows linearly with books, members, loans and waiting requests. Member waitlist lookup identifies the relevant ISBNs directly, but calculating a member's exact position requires scanning the relevant deque. Export has separate disk and sorting costs: O(S + L log L) for S stored records and L loans, assuming bounded record sizes and ordinary hashing.

![Measured ISBN searching performance](docs/performance/NCL-actual-ISBN-search.png)

*Figure: Measured last-ISBN search times on logarithmic axes, based on the assessment benchmark.*

[Download the original assessment benchmark CSV](docs/performance/benchmark_results.csv). The CSV stores timings in nanoseconds (`ns`) and match counts in records; the chart and terminal use microseconds (`µs`), where 1 µs = 1,000 ns.

The measured results support the design choices. Dictionary construction cost more than list/deque construction, but dictionary lookup stayed around 0.06 µs as the catalogue grew. Linear last-ISBN search increased from 23.477 µs at 1,000 records to 243.890 µs at 10,000. At 100,000, indexed multi-field search took 5,223.6 µs versus 47,185.2 µs for linear filtering (about nine times faster). Deque front removal took 0.038 µs compared with 32.153 µs for list removal. Merge Sort ranking rose from 2,521.0 µs at 1,000 records to 33,293.3 µs at 10,000, broadly consistent with O(N log N). These empirical trends support, but do not prove, the theoretical complexities.

### Memory (T30)

`tracemalloc` measured Python allocations after generating and indexing independent catalogues. This is not total process RAM. KiB means kibibytes (1 KiB = 1,024 bytes).

| Books | Current (KiB) | Peak (KiB) |
| ---: | ---: | ---: |
| 1,000 | 699.7 | 700.0 |
| 10,000 | 7,506.7 | 7,507.0 |
| 100,000 | 75,935.2 | 75,935.5 |

Memory increased approximately tenfold from 10,000 to 100,000 books, supporting O(N) catalogue storage growth.

## 6. Automated testing

1. Exit the running application using main menu `0`, or open a new terminal in the project folder.
2. Run the complete test suite:

   ```powershell
   py -m unittest -v
   ```

3. Check the final summary. `OK` means all executed tests passed. On Linux/macOS, use `python3 -m unittest -v`.

Automated unit tests provide repeatable checks of library logic without having to navigate the menus manually. They cover input validation, stock and loan consistency, searching, FIFO allocation, fines, sorting, export/reload, pagination and boundary conditions. They use in-memory records or temporary directories without modifying the original CSVs.

**Assessment result:** 24 tests passed in 1.267 seconds, with no failures or errors.

![24 automated tests passed](docs/testing/Automated_test.png)

## 7. Requirements

The following functional (FR) and non-functional (NFR) requirements are taken from the final technical report. Their identifiers are used in the test plan below to show which requirements each test covers.

### Functional requirements

| ID | Type of requirement | Description |
| --- | --- | --- |
| FR1 | Book management | Load, store and display book records and availability. |
| FR2 | Member management | Store and display member details, borrowed books and fines. |
| FR3 | Book searching | Search books by individual or multiple parameters. |
| FR4 | Borrowing | Issue books, create loans and update availability. |
| FR5 | Returning | Process returns, update stock and mark loans as inactive. |
| FR6 | Waitlist management | Automatically allocate available books using FIFO. |
| FR7 | Borrowing analytics | Display most borrowed books. |
| FR8 | Stock management | Add new books and increase existing quantities. |
| FR9 | Loan management | View and filter active, inactive and overdue loans. |
| FR10 | Fine management | Calculate overdue fines and update outstanding balances. |
| FR11 | Waitlist tracking | View waiting positions by ISBN or Member ID. |
| FR12 | Sorting | Sort books by title, author, ISBN and availability. |
| FR13 | Data generation | Generate unique book records with specified quantity ranges. |
| FR14 | Performance analysis | Display data structures and compare execution times across input sizes. |
| FR15 | Data persistence | Export modified records on exit and reload saved sessions. |

### Non-functional requirements

| ID | Type of requirement | Description |
| --- | --- | --- |
| NFR1 | Performance | Average O(1) book and member lookups. |
| NFR2 | Search efficiency | Use secondary indexes to improve searching. |
| NFR3 | Queue efficiency | Support O(1) enqueue and dequeue operations. |
| NFR4 | Sorting efficiency | Use Merge Sort with O(N log N) complexity. |
| NFR5 | Scalability | Support datasets of 100 to 100,000 records. |
| NFR6 | Memory efficiency | Maintain linear memory growth as data increases. |
| NFR7 | Usability | Provide clear menus and consistent navigation. |
| NFR8 | Readability | Display a maximum of 20 records per page. |
| NFR9 | Validation | Validate user inputs before processing. |
| NFR10 | Reliability | Handle invalid operations and malformed data. |
| NFR11 | Data integrity | Maintain consistency across related records. |
| NFR12 | Data protection | Preserve original CSV files during operations and exports. |
| NFR13 | Maintainability | Use modular, reusable and documented code. |
| NFR14 | Portability | Run locally without external dependencies. |
| NFR15 | Testing | Support automated tests and repeatable performance measurements. |

## 8. Test plan and evidence

The 30 planned cases cover normal, erroneous and extreme/boundary scenarios against the functional (FR) and non-functional (NFR) requirements in the report. T20 and T29 use targeted unit tests, and T30 uses a memory measurement command. The screenshot links open the original evidence individually; they are not embedded repeatedly, keeping this page readable.

**Reproduction:** Each menu sequence starts at the main menu unless stated otherwise. When testing independently, use original data and the fixed demonstration date (14 December 2026). If a test changes records, exit with `0 → 2` to discard changes and restart with source `1`. For a populated result table, press `E` to return to its menu, then `0` if needed to reach the main menu. Empty result views may return immediately.

**Evidence context:** Some early screenshots (T01–T08) show 16 December 2026 and a continuous session rather than the original fixed-date dataset. The table distinguishes the planned baseline from the captured outcomes. In particular, T02/T08 have higher fines and T06 has a shorter first queue following T05. These are setup/date differences, not application defects. Requirement identifiers follow the final report: FR10 is fine management and FR11 is waitlist tracking.

### Normal tests (T01–T10)

| Test | Description | Type | Test data / input | Expected outcome | Actual outcome | Comment / action | Screenshot evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T01 | Book display and pagination (FR1, NFR7–8) | Normal | Menu `1`; original 1,000 books; `N`, `B`, `E`. | 20 records per page; move forward, back and exit. | Page 1/50 and 2/50 displayed; back and exit worked. | Pass | [test1a.png](docs/testing/test1a.png)<br>[test1b.png](docs/testing/test1b.png)<br>[test1c.png](docs/testing/test1c.png) |
| T02 | Member management (FR2) | Normal | Menu `2 → 1` to view all members; `2 → 2`, Member ID `M007` (William Anderson). | 100 members; one active loan and £9.50 total fines on 14 Dec. | One active loan; £2.00 outstanding + £8.50 accrued = £10.50 on 16 Dec. | Pass — date-adjusted fine | [test2a.png](docs/testing/test2a.png) |
| T03 | Individual and combined searches (FR3, NFR2) | Normal | Menu `3`: `1` ISBN `9780000000002`; `2` title `PYTHON foundations`; `3` author `Daniel Smith`; `4` genre `Computing`; `5` availability `Unavailable`; `6` genre `Computing` AND availability `Available` (other fields blank). | Return matching books for each of the six searches. | ISBN/title/author: one each; Computing: 200; Unavailable: 15; combined: 185. Timings displayed. | Pass | [test3a.png](docs/testing/test3a.png)<br>[test3b.png](docs/testing/test3b.png)<br>[test3c.png](docs/testing/test3c.png)<br>[test3d.png](docs/testing/test3d.png) |
| T04 | Borrow available book (FR4) | Normal | Menu `6`: member `M099`, ISBN `9780000000002` (Python Foundations); verify `8 → 5`, `M099`. | Create active loan; reduce available copies from 3 to 2. | L0501 created; stock 3 → 2; due 30/12/2026 in the captured 16 Dec session. | Pass | [test4a.png](docs/testing/test4a.png)<br>[test4b.png](docs/testing/test4b.png) |
| T05 | Return and FIFO allocation (FR5–6, NFR11) | Normal | Menu `9 → 2`: ISBN `9780000000019` (Data Structures and Algorithms); menu `7`: `M001`, same ISBN; inspect `9 → 2` again. | Mark original loan inactive; allocate to first waiter M002; queue 3 → 2. | L0472 inactive; M002 allocated L0502; queue now M003, M004; stock stays 0. | Pass | [test5a.png](docs/testing/test5a.png)<br>[test5b.png](docs/testing/test5b.png)<br>[test5c.png](docs/testing/test5c.png) |
| T06 | Multiple waiting queues (FR11) | Normal | Menu `9 → 3`: `M003`; menu `6`: `M099`, ISBN `9780000000019` (Data Structures and Algorithms); repeat with `9780000000026` (Computer Networks). | Independent queue positions; from original data M099 joins at 4 and 6. | After T05, M003 positions 1 and 5; M099 joined positions 3 and 6. | Pass — queue setup changed | [test6a.png](docs/testing/test6a.png)<br>[test6b.png](docs/testing/test6b.png)<br>[test6c.png](docs/testing/test6c.png) |
| T07 | Ranking and sorting (FR7, FR12) | Normal | Menu `12 → 1` (title A–Z); menu `10` (most borrowed); existing catalogue. | Correct alphabetical order and descending borrowing counts. | Accounting Handbook first alphabetically; Python Foundations ranked first with 13 loans in the modified session. | Pass | [test7a.png](docs/testing/test7a.png)<br>[test7b.png](docs/testing/test7b.png) |
| T08 | Loan history and overdue fines (FR9–10) | Normal | Menu `8 → 2`, `8 → 3`, `8 → 4` and `8 → 5`: `M007`; menu `7`: `M007`, ISBN `9780000000163` (Foundations of Distributed Systems); verify `2 → 2`, `M007`. | Return overdue loan; add £7.50 on 14 Dec; total outstanding £9.50. | 16 Dec session showed 101 active, 401 inactive, 40 overdue before return; L0390 inactive; £8.50 charged; £10.50 outstanding, £0 accrued. | Pass — date/session-adjusted | [test8a.png](docs/testing/test8a.png)<br>[test8b.png](docs/testing/test8b.png)<br>[test8c.png](docs/testing/test8c.png)<br>[test8d.png](docs/testing/test8d.png)<br>[test8e.png](docs/testing/test8e.png) |
| T09 | Add book and copies (FR8) | Normal | Menu `4`: ISBN `9789000000012`, title `Testing Algorithms`, author `Test Author`, genre `Computing`, quantity `2`; menu `5`: same ISBN, add `3`. | Insert book; stock becomes five available copies. | Book created with 2/2 available; stock increased to 5/5. | Pass | [test9a.png](docs/testing/test9a.png)<br>[test9b.png](docs/testing/test9b.png) |
| T10 | Export and reload (FR15, NFR12) | Normal | Menu `5`: ISBN `9780000000002` (Python Foundations), add `2`; exit `0 → 3`, then `0 → 1`; restart and select source `2`, new export; search `3 → 1`, same ISBN. | Cancel preserves changes; export four files without overwriting originals; reload 5/7 stock. | Export and reload shown; stock 5/7 retained. Original-file hash protection checked by the automated export/reload test. | Pass | [test10a.png](docs/testing/test10a.png)<br>[test10b.png](docs/testing/test10b.png)<br>[test10c.png](docs/testing/test10c.png)<br>[test10d.png](docs/testing/test10d.png)<br>[test10e.png](docs/testing/test10e.png)<br>[Automated_test.png](docs/testing/Automated_test.png) |

### Erroneous tests (T11–T20)

| Test | Description | Type | Test data / input | Expected outcome | Actual outcome | Comment / action | Screenshot evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T11 | Invalid menu selection (NFR7, NFR9) | Erroneous | Main menu `18`. | Reject unsupported choice. | Error requested a number from 0 to 17. | Pass | [test11a.png](docs/testing/test11a.png) |
| T12 | Invalid ISBN format (FR3, NFR9) | Erroneous | Menu `3 → 1`; ISBN `abc`. | Reject invalid ISBN. | 13-digit ISBN requested. | Pass | [test12a.png](docs/testing/test12a.png) |
| T13 | Invalid member (FR4, NFR9) | Erroneous | Menu `6`: Member ID `M999`, ISBN `9780000000002` (Python Foundations). | Reject borrowing by unregistered member. | Member ID not found. | Pass | [test13a.png](docs/testing/test13a.png) |
| T14 | Duplicate ISBN (FR8, NFR11) | Erroneous | Menu `4`: ISBN `9780000000002` (existing Python Foundations), title `Duplicate`, author `Test Author`, genre `Computing`, quantity `2`. | Reject duplicate ISBN. | Existing ISBN detected; advised Add Copies. | Pass | [test14a.png](docs/testing/test14a.png) |
| T15 | Invalid stock quantity (FR8, NFR9) | Erroneous | Menu `5`: ISBN `9780000000002` (Python Foundations); additional copies `0`, then `-5`. | Reject both non-positive quantities. | Both rejected; positive whole number required. | Pass | [test15a.png](docs/testing/test15a.png)<br>[test15b.png](docs/testing/test15b.png) |
| T16 | Duplicate active loan (FR4, NFR11) | Erroneous | Menu `6`: Member ID `M001`, ISBN `9780000000019` (Data Structures and Algorithms), already borrowed. | Prevent duplicate active loan. | Existing active loan detected. | Pass | [test16a.png](docs/testing/test16a.png) |
| T17 | Duplicate waitlist request (FR6, NFR11) | Erroneous | Menu `6`: Member ID `M002`, ISBN `9780000000019` (Data Structures and Algorithms), already waiting. | Prevent duplicate request for the same book. | Existing waiting request detected. | Pass | [test17a.png](docs/testing/test17a.png) |
| T18 | Invalid return (FR5, NFR10) | Erroneous | Menu `7`: Member ID `M099`, ISBN `9780000000002` (Python Foundations); original data. | Reject return without active loan. | No active loan found for that member/book. | Pass | [test18a.png](docs/testing/test18a.png) |
| T19 | Invalid search parameters (FR3, NFR9) | Erroneous | Menu `3 → 5`: availability `yes`; menu `3 → 6`: leave all five search fields blank. | Reject invalid availability and empty combined search. | Both rejected with clear validation messages. | Pass | [test19a.png](docs/testing/test19a.png)<br>[test19b.png](docs/testing/test19b.png) |
| T20 | Invalid CSV data (NFR10, NFR11) | Erroneous | Targeted T20 unit test; duplicate ISBN `9780000000002` in a temporary books.csv (see commands below). | Reject inconsistent data without changing original CSVs. | Unit test passed; expected ValueError verified. | Pass | [test20a.png](docs/testing/test20a.png) |

### Extreme and boundary tests (T21–T30)

| Test | Description | Type | Test data / input | Expected outcome | Actual outcome | Comment / action | Screenshot evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T21 | Borrow last available copy (FR4, NFR11) | Boundary | Menu `6`: `M099`, ISBN `9780000000187` (Foundations of Systems Analysis); `3 → 6`: same ISBN and `Unavailable`; menu `7`: same member and ISBN. | Stock reaches zero; availability index updates; return restores stock. | Stock 1 → 0, one unavailable result, return 0 → 1. | Pass | [test21a.png](docs/testing/test21a.png)<br>[test21b.png](docs/testing/test21b.png)<br>[test21c.png](docs/testing/test21c.png) |
| T22 | Multiple FIFO allocations (FR6, FR8) | Boundary | Menu `5`: ISBN `9780000000019` (Data Structures and Algorithms), add `4`; verify `9 → 2`, same ISBN. | Allocate to M002, M003, M004 in order; retain one available copy. | Three loans created in FIFO order; 1/5 available; empty queue. | Pass | [test22a.png](docs/testing/test22a.png)<br>[test22b.png](docs/testing/test22b.png) |
| T23 | Return on due date (FR10) | Boundary | Start with `--as-of 2026-12-14`; menu `7`: `M015`, ISBN `9780000000194` (Foundations of Digital Technologies), due 14/12/2026. | Complete loan without additional fine. | L0437 inactive; £0.00 fine added. | Pass | [test23a.png](docs/testing/test23a.png) |
| T24 | Large catalogue generation (FR13, NFR5) | Extreme | Menu `13`: 99,000 additional books, minimum copies `1`, maximum `5`; menu `11 → 7`. | Catalogue increases from 1,000 to 100,000 unique records. | 99,000 generated; 100,000 unique ISBNs; lists contain 100,000 references. | Pass | [test24a.png](docs/testing/test24a.png)<br>[test24b.png](docs/testing/test24b.png) |
| T25 | Structure loading (FR14, NFR5) | Extreme | Menu `14`: synthetic sizes `100`, `1000`, `10000`, `100000`. | Compare list, dictionary and deque construction independently of CSV loading. | All four sizes measured; construction times displayed; startup time measured separately. | Pass | [test25a.png](docs/testing/test25a.png)<br>[test25b.png](docs/testing/test25b.png) |
| T26 | Search scalability (FR14, NFR1–2) | Extreme | Menu `15`: synthetic sizes `100`, `1000`, `10000`, `100000`. | Compare last/missing ISBN linear, binary and hash lookup, plus genre and multi-field filtering. | All four sizes completed; sort preparation and matching counts displayed. | Pass | [test26a.png](docs/testing/test26a.png)<br>[test26b.png](docs/testing/test26b.png)<br>[test26c.png](docs/testing/test26c.png) |
| T27 | Queue scalability (FR14, NFR3) | Extreme | Menu `16`: synthetic queue sizes `100`, `1000`, `10000`, `100000`. | Compare list/deque append and front removal. | All sizes measured; at 100,000, front removal 32.153 µs (list), 0.038 µs (deque). | Pass | [test27a.png](docs/testing/test27a.png) |
| T28 | Sorting scalability (FR14, NFR4) | Extreme | Menu `17`: synthetic sizes `100`, `1000`, `10000`, `100000`. | Complete and verify Merge Sort rankings across all sizes. | All sizes completed; 452,129.8 µs at 100,000 books. | Pass | [test28a.png](docs/testing/test28a.png) |
| T29 | Empty library and large queue (NFR10, NFR13–15) | Extreme/Boundary | Targeted T29 unit tests: empty catalogue; 1,000 waiting members `T0000`–`T0999` for one copy (see commands below). | Safe empty search/sort; first waiter receives returned book, remaining positions update. | Both unit tests passed in 0.005 seconds. | Pass | [test29a.png](docs/testing/test29a.png) |
| T30 | Memory scalability (NFR6) | Extreme | T30 memory experiment: independent catalogues of `1000`, `10000`, `100000` books, minimum copies `1`, maximum `5` (see commands below). | Approximately linear allocation growth as catalogue expands. | Current allocations 699.7, 7,506.7 and 75,935.2 KiB respectively. | Pass — approximate growth | [test30a.png](docs/testing/test30a.png) |

### Commands for tests outside the main menu

Exit with `0` from the main menu before running the following in the project terminal. They do not change the original data files.

**T20 — Malformed CSV (temporary duplicate ISBN):**

```powershell
py -m unittest -v test_library.LibraryTests.test_malformed_csv_rejected
```

**T29 — Empty catalogue and 1,000 waiting members:**

```powershell
py -m unittest -v test_library.BoundaryTests.test_empty_library_and_sort test_library.BoundaryTests.test_extreme_queue_1000
```

**T30 — Python memory allocations:**

```powershell
py -c "import tracemalloc; from library import Library; print('Books | Current KiB | Peak KiB'); exec('for n in (1000, 10000, 100000):\n tracemalloc.start()\n lib = Library()\n lib.generate_books(n, 1, 5)\n current, peak = tracemalloc.get_traced_memory()\n print(n, round(current/1024, 1), round(peak/1024, 1))\n tracemalloc.stop()\n del lib')"
```

An erroneous test passes if the invalid operation is rejected as expected. No intentional software failures are recorded. For NFR13, code inspection supports modularity and maintainability; NFR14 is supported by local execution and standard-library dependency review. The timing experiments provide practical evidence of growth trends rather than formal proofs of Big-O.

