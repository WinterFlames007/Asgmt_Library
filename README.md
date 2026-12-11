# NCL-Coll Library · CMP607 A1

A local Python terminal application for finding books, issuing and returning loans, handling waiting members and viewing borrowing statistics. The working catalogue lives in Python dictionaries. CSV files preserve changes between sessions.

## Run it on Windows

1. Extract the ZIP. Open the extracted folder containing main.py.
2. Open PowerShell in that folder. With Python 3.10 or newer installed, run:

   ```powershell
   py main.py
   ```

3. Enter 1 to list books or 3 to list members. The starter catalogue includes Python Basics (B1, two copies), Data Skills (B2, one copy), and Northern Stories (B3, three copies). Members M001, M002 and M003 are Alice, Ben and Chloe. Enter 0 to exit.

No dependency installation is needed for the application, tests or benchmark. The packaged run used Python 3.12.16 on Linux. On macOS/Linux use python3 wherever the Windows instructions use py.

## Try the waitlist

Use B2 on a fresh copy. Enter 4, B2, M001 and 14 when prompted. Alice now has the only copy. Repeat option 4 for Ben (M002), then Chloe (M003). Option 11 shows Ben first. Choose 5, B2, M001 to return Alice’s copy. The terminal confirms the new loan to Ben. Choose 6 and enter M002 to see it. Option 11 now shows Chloe first. Restart and use option 13 with a limit of 3. Data Skills has two successful loans.

## Menu guide

| Options | Action |
|---|---|
| 1, 2 | List books or search. Pick a field number or type its name, then enter the value. The result appears immediately. Pick 7 for combined filters and press Enter after the last filter. Availability accepts yes/no or true/false. |
| 3, 6 | List members and balances, or display one member’s active loans. |
| 4, 5 | Borrow or join a queue, or return a loan. Use the short book ID displayed beside the title. |
| 7, 8 | Add a book or register a member. Optional text fields accept Enter. Enter 0 for unknown page count. |
| 9, 10 | Add or remove copies. Extra copies are offered to waiting members in order. |
| 11, 12 | View a book’s waitlist or cancel a waiting member’s request. |
| 13, 15 | Rank books by lifetime loans, or view loan history. Equal counts are ordered by ISBN. |
| 14 | Record payment against a member’s fine. The prototype charges 50p per overdue day on return. |
| 16, 17, 0 | Delete an unused book, delete an unused member, or exit. |

## Where the work happens

| File or folder | Purpose |
|---|---|
| main.py | Opens the data folder, takes the session lock and starts the menu. |
| library_app/models.py | Defines Book, Member and Loan records. |
| library_app/core.py | Holds the catalogue by ISBN, members by ID, field indexes, active loans, FIFO waitlists and merge sort. |
| library_app/cli.py | Reads menu choices, displays results and commits valid changes. |
| library_app/storage.py | CSVStorage loads validated records and saves complete snapshots. |
| data/ | Four starter CSVs. After a change, CURRENT identifies the active snapshot under data/snapshots/. |
| tests/test_report.py | Ten numbered tests corresponding to the report table. |
| tests/test_library.py | Additional validation, storage and error-handling tests. |
| benchmark.py, plot_results.py | Measure nine workloads and draw the ISBN search graph. |
| results/ | Measured runtimes, environment and graph. |
| DEPLOYMENT.md | Launch, backup and recovery instructions. |

## Verify the assignment

```powershell
py -m unittest discover -s tests -v
py benchmark.py
```

Tests use independent records and temporary directories. Benchmarks generate catalogues of 100, 1,000 and 10,000 books. To regenerate the supplied graph, install matplotlib with `py -m pip install matplotlib` and run `py plot_results.py`. This optional dependency draws the figure from the measured CSV. The project runs one writing session per data folder.

## Capture your own test evidence

Run `py evidence.py 1` for report row 1. Replace 1 with any number up to 10. Each command runs the corresponding test with independent data, prints the scenario input and observed assertion values, and reports OK or a failure. On Windows press Win + Shift + S to capture the command, input and results together. Save the image as T01.png through T10.png. Place the image beside the matching row or refer to its numbered figure in an appendix. For interactive menu evidence use a separate freshly extracted folder and capture the menu prompts as you enter values.

Run `py benchmark.py` to print the median seconds per operation for all three sizes. The CSV keeps nanoseconds for precision. Run `py plot_results.py` to update the search graph from that CSV. In PowerShell use `Start-Process .\results\search_performance.png` to open it.
