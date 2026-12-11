"""Run a numbered report test and display the values observed by its assertions."""
import argparse
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / 'tests'))
from test_report import ReportTests

INPUTS = [
    'Add B1 Python Basics, A. Khan, ISBN 9780000000019, Computing, 2 copies. Register M001 Alice.',
    'B1 Python Basics available, B2 Data Skills unavailable. Search title, ISBN, author, genre, availability and genre + availability.',
    'Alice borrows B1 from 2 copies on 1 Oct 2026. Return on 15 Oct and reload the saved CSVs.',
    'Try another title with the same ISBN, then another member with ID M001.',
    'Alice borrows the only B1. Ben tries to return it.',
    'Alice takes the last B1. Ben requests it. Check stock, waitlist and borrowing count.',
    'Alice borrows B1. Ben then Chloe request it. Alice returns it on 1 Oct 2026.',
    'Ben queues before Chloe for B1. Ben requests it again.',
    'Issue B1 three times and B2 twice. Return the third B1 loan one day late.',
    'Generate 10,000 books. Search last ISBN 1000000009999, then missing ISBN 9999999999999.',
]


class EvidenceCase(ReportTests):
    trace_inputs = True

    def assertEqual(self, first, second, msg=None):
        if isinstance(first, dict) and 'Books.csv' in first:
            print('Stored records identical to the before-test snapshot:', first == second)
        else:
            print(f'Observed {first!r}   |   Expected {second!r}')
        super().assertEqual(first, second, msg)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('number', type=int, choices=range(1, 11))
    number = parser.parse_args().number
    name, = [method for method in unittest.defaultTestLoader.getTestCaseNames(ReportTests)
             if method.startswith(f'test_{number:02d}_')]
    print(f'Test {number} - {name[8:].replace("_", " ")}')
    print('Input:', INPUTS[number-1])
    suite = unittest.TestSuite([EvidenceCase(name)])
    result = unittest.TextTestRunner(stream=sys.stdout).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
