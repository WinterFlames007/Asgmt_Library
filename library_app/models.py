"""Typed records. Money is stored as whole pence; dates use ISO format."""
from dataclasses import dataclass


@dataclass
class Book:
    book_id: str
    isbn: str
    title: str
    author: str
    genre: str
    total_copies: int
    available_copies: int
    borrow_count: int = 0
    publisher: str = ''
    pages: int = 0

    @property
    def available(self):
        return self.available_copies > 0


@dataclass
class Member:
    member_id: str
    name: str
    fines_pence: int = 0
    badge: str = ''
    contact: str = ''
    course: str = ''


@dataclass
class Loan:
    loan_id: str
    member_id: str
    book_id: str
    borrowed_on: str
    due_on: str
    returned_on: str = ''
    fine_pence: int = 0
