# Deployment and recovery

## Requirements

Python 3.10+; terminal; a writable extracted project folder. No build step, external database,
credentials or mandatory third-party packages. Standard-library modules include csv, datetime,
collections, dataclasses, pathlib, unittest and time. matplotlib is optional for charts only.

Windows: open PowerShell in the extracted project and run `py main.py`.
Linux/macOS: `python3 main.py`. The default data path is relative to main.py, so launching from
another current working directory is supported. `py main.py --data-dir "C:\path\to\data"`
selects another prepared dataset. An empty directory is not silently initialised.

## Backup and CSV saving

Back up the entire `data` folder with the application closed. Before the first change, the four CSVs
in that folder are the current state. Every successful change creates a new subfolder containing
all four tables, flushes the files and atomically replaces `data/CURRENT` with the new folder ID.
This avoids committing half of a borrowing/return operation when a normal write fails. It does
not guarantee recovery from every hardware/power-loss/filesystem failure.

All earlier snapshots remain. Orphan snapshots from failed saves are never read automatically.
Delete old snapshots only while the program is closed, after a backup, and never delete the
snapshot named in CURRENT. Keep a recent backup for recovery.

If a load fails, stop and inspect the named CSV problem; no corrupt table is silently replaced.
Restore the entire data folder from a known-good backup. Alternatively, with the program closed,
copy the ID of a known-good complete snapshot into CURRENT. To restore the three-book teaching catalogue, close the app, back up the current data folder and copy the complete data folder from a fresh extraction of the ZIP.

## Session lock

A `.writer.lock` file prevents two CLI instances from modifying the same dataset. Normal exit removes
it. After an interrupted process or computer crash, it can remain. Confirm all instances using that
data directory are closed, back up the directory, then delete only `.writer.lock` and restart.
Never remove a lock to force access while another process is running.

## Common problems

- `py` not found: install/select Python; on Linux/macOS use python3.
- Cannot open file: enter the extracted folder containing main.py.
- Invalid CSV header: use the new schemas, not the legacy files renamed to new filenames.
- Save/permission failure: the prior committed snapshot remains current; fix folder permissions or disk space and retry.
- Missing table: restore a complete snapshot/backup, including the header-only Waitlists.csv when empty.
- Large fines: loans imported with the optional migration utility date from 2024. Use new demo records for current-date demonstrations.

## Verification

Run `py -m unittest discover -s tests -v`. Tests use temporary directories and do not change real data.
Run `py benchmark.py` to regenerate performance results, then optionally `py plot_results.py`.
This version was executed and tested on Linux; Windows commands are provided but were not executed
on a Windows host during preparation.
