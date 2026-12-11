"""One-time conversion of the supplied legacy CSV schema (never overwrites data)."""
import argparse
import csv
from pathlib import Path
from library_app.core import Library, LibraryError
from library_app.models import Loan
from library_app.storage import tables, decode, SCHEMAS


def read(path):
    with path.open(newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def migrate(source, destination):
    destination = Path(destination)
    if destination.exists() and any(destination.iterdir()):
        raise LibraryError('Destination must be empty; migration never overwrites existing data.')
    lib = Library()
    for b in read(Path(source) / 'Books.csv'):
        lib.add_book(b['Book ID'], b['ISBN'], b['Title'], b['Author'], 'Uncategorised',
                     int(b['Copies Available']), b['Publisher'], int(b['Pages']))
    for m in read(Path(source) / 'Students.csv'):
        lib.register_member(m['Student ID'], m['Student Name'], m['Student Badge Number'],
                            m['Student Contact'], m['Student Course'])
    for i, row in enumerate(read(Path(source) / 'Borrowings.csv'), 1):
        book, member = lib._book(row['Book ID']), lib._member(row['Student ID'])
        # The old copy count means AVAILABLE copies, so add active loans to total stock.
        book.total_copies += 1
        book.borrow_count += 1
        lib._loans[str(i)] = Loan(str(i), member.member_id, book.book_id,
                                 row['Lending Date'], row['Due Date'])
    data = tables(lib)
    decode(data)  # Reject broken relationships before writing any migrated tables.
    destination.mkdir(parents=True, exist_ok=True)
    for name, header in SCHEMAS.items():
        with (destination / name).open('w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=header)
            writer.writeheader(); writer.writerows(data[name])
    return len(lib._books), len(lib._members), len(lib._loans)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        print('Migrated books, members, loans:', migrate(args.source, args.output))
    except (OSError, ValueError, KeyError, csv.Error) as exc:
        parser.exit(1, f'Migration failed: {exc}\n')
