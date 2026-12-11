"""Terminal interface; each write works on a copy and commits before success."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from .core import LibraryError
from .storage import StorageError


def integer(prompt):
    try:
        return int(input(prompt).strip())
    except ValueError:
        raise LibraryError('Enter a whole number.') from None


def money(pence):
    return f'GBP {pence // 100}.{pence % 100:02d}'


def show_books(books):
    if not books:
        print('No books found.')
    for b in books:
        print(f'{b.book_id} | {b.title} | {b.author} | ISBN {b.isbn} | {b.genre} | '
              f'Available: {b.available} ({b.available_copies}/{b.total_copies}) | Borrowed: {b.borrow_count}')


def show_loans(loans):
    if not loans:
        print('No loans found.')
    for l in loans:
        print(f'Loan {l.loan_id} | Member {l.member_id} | Book {l.book_id} | '
              f'Borrowed {l.borrowed_on} | Due {l.due_on} | Returned {l.returned_on or "ACTIVE"} | Fine {money(l.fine_pence)}')


def allocations(loans):
    for l in loans:
        print(f'Waitlist: book {l.book_id} automatically lent to member {l.member_id}, due {l.due_on}.')


class Application:
    def __init__(self, store):
        self.store = store
        self.library = store.load()

    def change(self, operation, *args):
        candidate = deepcopy(self.library)
        result = getattr(candidate, operation)(*args)
        self.store.save(candidate)
        self.library = candidate
        return result

    def run(self):
        menu = '''
NCL-Coll Library
1 List books           2 Search books          3 List members
4 Borrow / join queue  5 Return book           6 Member active loans
7 Add book             8 Register member       9 Add copies
10 Remove copies      11 View waitlist        12 Cancel waitlist
13 Most borrowed      14 Pay fine             15 Loan history
16 Delete book        17 Delete member         0 Exit
'''
        while True:
            try:
                print(menu)
                choice = input('Choose: ').strip()
                if choice == '0':
                    print('Goodbye. Successful changes have already been saved.')
                    return
                self.dispatch(choice)
            except (LibraryError, StorageError) as exc:
                print(f'Error: {exc}')
            except (EOFError, KeyboardInterrupt):
                print('\nSession closed. Previously committed changes are saved.')
                return

    def dispatch(self, choice):
        lib = self.library
        if choice == '1':
            show_books(lib.books())
        elif choice == '2':
            fields = lib.SEARCH_FIELDS
            labels = ['book ID', 'ISBN', 'title', 'author', 'genre', 'availability']
            for index, label in enumerate(labels, 1):
                print(f'{index}. {label}')
            print('7. Combine fields')
            selected = input('Search by number or field name (0 to cancel): ').strip().lower()
            combined = selected == '7'
            criteria = {}
            while True:
                if combined:
                    selected = input('Choose field (Enter to show matches): ').strip().lower()
                    if not selected and criteria:
                        break
                if selected == '0':
                    return
                if selected in [str(i) for i in range(1, len(fields) + 1)]:
                    selected = fields[int(selected) - 1]
                field = selected.replace(' ', '_')
                if field not in fields:
                    raise LibraryError('Choose a listed field or its number.')
                label = labels[fields.index(field)]
                prompt = 'Available? (yes/no): ' if field == 'availability' else f'Enter {label}: '
                value = input(prompt).strip()
                if field == 'availability':
                    value = {'yes': 'true', 'no': 'false'}.get(value.lower(), value)
                criteria[field] = value
                if not combined:
                    break
            matches = lib.search(**criteria)
            print(f'{len(matches)} matching book(s).')
            show_books(matches)
        elif choice == '3':
            members = lib.members()
            if not members:
                print('No members registered.')
            for m in members:
                print(f'{m.member_id} | {m.name} | Active loans: {len(lib.member_loans(m.member_id))} | Fines: {money(m.fines_pence)}')
        elif choice == '4':
            result, loan = self.change('borrow', input('Book ID: '), input('Member ID: '), integer('Loan days (1-365): '))
            if result == 'queued':
                print('Book unavailable. Member added to the FIFO waitlist. Automatic loans last 14 days.')
            else:
                print(f'Loan {loan.loan_id} saved; due {loan.due_on}.')
        elif choice == '5':
            fine, loans = self.change('return_book', input('Book ID: '), input('Member ID: '))
            print('Return saved. Fine added: ' + money(fine)); allocations(loans)
        elif choice == '6':
            show_loans(lib.member_loans(input('Member ID: ')))
        elif choice == '7':
            args = [input(label + ': ') for label in ('Book ID', 'ISBN', 'Title', 'Author', 'Genre')]
            args += [integer('Number of copies (0 or more): '), input('Publisher (optional): '), integer('Pages (0 if unknown): ')]
            self.change('add_book', *args); print('Book saved.')
        elif choice == '8':
            args = [input(label + ': ') for label in ('Member ID', 'Name', 'Badge (optional)', 'Contact (optional)', 'Course (optional)')]
            self.change('register_member', *args); print('Member saved.')
        elif choice == '9':
            loans = self.change('add_copies', input('Book ID: '), integer('Copies to add: '))
            print('Copies saved.'); allocations(loans)
        elif choice == '10':
            self.change('remove_copies', input('Book ID: '), integer('Copies to remove: ')); print('Copies removed.')
        elif choice == '11':
            queue = lib.waitlist(input('Book ID: '))
            if not queue:
                print('Waitlist is empty.')
            for i, member_id in enumerate(queue, 1):
                print(f'{i}. Member {member_id}')
        elif choice == '12':
            self.change('cancel_waitlist', input('Book ID: '), input('Member ID: ')); print('Waitlist entry removed.')
        elif choice == '13':
            show_books(lib.most_borrowed(integer('How many results? ')))
        elif choice == '14':
            member_id = input('Member ID: ')
            try:
                amount = Decimal(input('Payment in pounds, for example 2.50: ').strip())
                if not amount.is_finite() or amount <= 0 or amount > Decimal('10000000') or amount * 100 != (amount * 100).to_integral_value():
                    raise InvalidOperation()
                pence = int(amount * 100)
            except (InvalidOperation, ValueError):
                raise LibraryError('Enter a positive amount with no fractions of a penny (maximum GBP 10000000).') from None
            balance = self.change('pay_fine', member_id, pence)
            print('Payment saved. Remaining balance: ' + money(balance))
        elif choice == '15':
            show_loans(lib.history())
        elif choice in ('16', '17'):
            identifier = input('Book ID: ' if choice == '16' else 'Member ID: ')
            if input('Confirm deletion (yes/no): ').strip().lower() == 'yes':
                self.change('delete_book' if choice == '16' else 'delete_member', identifier)
                print('Record deleted.')
            else:
                print('Deletion cancelled.')
        else:
            raise LibraryError('Choose a menu option from 0 to 17.')
