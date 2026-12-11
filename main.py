"""Run using: py main.py (Windows), python3 main.py (macOS/Linux)."""
import argparse
from pathlib import Path
from library_app.cli import Application
from library_app.storage import CSVStorage, StorageError


def main():
    parser = argparse.ArgumentParser(description='NCL-Coll Library prototype')
    parser.add_argument('--data-dir', type=Path, default=Path(__file__).resolve().parent / 'data')
    args = parser.parse_args()
    store = CSVStorage(args.data_dir)
    try:
        store.acquire()
        Application(store).run()
        return 0
    except (StorageError, OSError) as exc:
        print(f'Cannot open library: {exc}')
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nSession closed.')
        return 0
    finally:
        try:
            store.release()
        except OSError as exc:
            print(f'Could not remove the session lock: {exc}. See DEPLOYMENT.md.')


if __name__ == '__main__':
    raise SystemExit(main())
