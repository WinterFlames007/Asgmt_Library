"""Measure the report workloads on generated records, isolated from the live CSVs."""
import csv
import platform
import statistics
import sys
import tempfile
from collections import deque
from copy import deepcopy
from datetime import date
from pathlib import Path
from time import perf_counter

from library_app.core import Library
from library_app.storage import CSVStorage

RESULTS = Path(__file__).resolve().parent / 'results'
BATCHES = 7


def measure(operation, iterations):
    samples = []
    for _ in range(BATCHES):
        start = perf_counter()
        for _ in range(iterations):
            operation()
        samples.append((perf_counter() - start) * 1e9 / iterations)
    return statistics.median(samples)


def queue_removal(size, factory, iterations):
    members = list(range(size))
    times = []
    for _ in range(BATCHES):
        queues = [factory(members) for _ in range(iterations)]
        if factory is list:
            start = perf_counter()
            for queue in queues:
                queue.pop(0)
        else:
            start = perf_counter()
            for queue in queues:
                queue.popleft()
        times.append((perf_counter() - start) * 1e9 / iterations)
    return statistics.median(times)


def catalogue(n):
    library = Library()
    library.register_member('TEST', 'Benchmark member')
    day = date(2026, 10, 1)
    for i in range(n):
        genre = 'Computing' if i % 10 == 0 else 'Other'
        library.add_book(str(i), str(1000000000000+i), f'Book {i}', 'Author', genre, 1)
        if i % 4 == 0:
            library.borrow(str(i), 'TEST', today=day)
            library.return_book(str(i), 'TEST', day)
    return library


def linear(records, isbn):
    for book in records:
        if book.isbn == isbn:
            return [deepcopy(book)]
    return []


def main():
    RESULTS.mkdir(exist_ok=True)
    rows = []
    for n in (100, 1000, 10000):
        library = catalogue(n)
        records = library.books()
        target = records[-1].isbn
        assert linear(records, target) == library.search(isbn=target)
        assert linear(records, 'absent') == library.search(isbn='absent') == []
        with tempfile.TemporaryDirectory() as directory:
            store = CSVStorage(directory)
            store.acquire()
            try:
                operations = [
                    ('linear_isbn_last_hit', lambda: linear(records, target), 100),
                    ('indexed_isbn_hit', lambda: library.search(isbn=target), 100),
                    ('linear_isbn_miss', lambda: linear(records, 'absent'), 100),
                    ('indexed_isbn_miss', lambda: library.search(isbn='absent'), 100),
                    ('indexed_genre', lambda: library.search(genre='Computing'), 3),
                    ('merge_rank_all', lambda: library.most_borrowed(n), 3),
                    ('csv_snapshot_save', lambda: store.save(library), 1),
                ]
                for name, operation, count in operations:
                    rows.append((n, name, round(measure(operation, count), 2), BATCHES, count))
                for name, factory in [('list_remove_first', list), ('deque_remove_first', deque)]:
                    rows.append((n, name, round(queue_removal(n, factory, 64), 2), BATCHES, 64))
            finally:
                store.release()
        print(f'\n{n:,} books (or waiting members for the queue tests)')
        for size, name, median_ns, _, _ in rows:
            if size == n:
                print(f'{name:24} {median_ns / 1e9:.10f} seconds per operation')
    with (RESULTS/'benchmark_results.csv').open('w', newline='', encoding='utf-8') as output:
        writer = csv.writer(output)
        writer.writerow(['n','operation','median_ns','repeats','iterations'])
        writer.writerows(rows)
    (RESULTS/'benchmark_environment.txt').write_text(
        f'Python {sys.version}\n{platform.platform()}\n{platform.machine()}\n'
        'perf_counter, seven batches, median nanoseconds per operation. Setup excluded.\n'
        'N is books or waiting members. Genre returns N/10 books. Counts are zero or one.\n'
        'Save includes validation and disk writes for N books, one member and N/4 closed loans.\n'
        'Queue measurements include loop overhead and one removal per freshly prepared queue.\n',
        encoding='utf-8')


if __name__ == '__main__':
    main()
