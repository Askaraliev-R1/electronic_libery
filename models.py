from abc import ABC, abstractmethod
from datetime import date, timedelta
from typing import Optional

from exceptions import ValidationError
from validators import (optional_text, require_text, validate_copies,
                        validate_group, validate_isbn, validate_name,
                        validate_phone, validate_year)


class Book(ABC):
    kind = "abstract"

    def __init__(self, title: str, author: str, year, genre: str,
                 copies=1, available: Optional[int] = None,
                 book_id: Optional[int] = None, isbn: str = "",
                 publisher: str = "", inventory: str = ""):
        self._id = book_id
        self._title = require_text(title, "Название")
        self._author = require_text(author, "Автор")
        self._genre = require_text(genre, "Жанр", 50)
        self._year = validate_year(year)
        self._copies = validate_copies(copies)
        self._available = self._copies if available is None else int(available)
        self._isbn = validate_isbn(isbn)
        self._publisher = optional_text(publisher, "Издательство")
        self._inventory = inventory or ""

    @property
    def id(self): return self._id

    @property
    def title(self): return self._title

    @property
    def author(self): return self._author

    @property
    def genre(self): return self._genre

    @property
    def year(self): return self._year

    @property
    def copies(self): return self._copies

    @property
    def available(self): return self._available

    @property
    def isbn(self): return self._isbn

    @property
    def publisher(self): return self._publisher

    @property
    def inventory(self): return self._inventory

    @property
    def file_path(self): return ""

    def is_available(self) -> bool:
        return self._available > 0

    def take(self) -> None:
        if not self.is_available():
            raise ValueError("Нет свободных экземпляров")
        self._available -= 1

    def give_back(self) -> None:
        if self._available >= self._copies:
            raise ValueError("Все экземпляры уже в библиотеке")
        self._available += 1

    @abstractmethod
    def loan_days(self) -> int:
        pass

    @abstractmethod
    def extra_info(self) -> str:
        pass

    def describe(self) -> str:
        text = (f"[{self._id}] {self._title} — {self._author}, "
                f"{self._year}, {self._genre}. "
                f"В наличии: {self._available}/{self._copies}. "
                f"{self.extra_info()}")
        if self._publisher:
            text += f" Издательство: {self._publisher}."
        if self._isbn:
            text += f" ISBN: {self._isbn}."
        if self._inventory:
            text += f" Инв. №: {self._inventory}."
        return text


class PrintedBook(Book):
    kind = "printed"

    def __init__(self, *args, shelf: str = "—", **kwargs):
        super().__init__(*args, **kwargs)
        self._shelf = (shelf or "—").strip()

    @property
    def detail(self): return self._shelf

    def loan_days(self) -> int:
        return 14

    def extra_info(self) -> str:
        return f"Бумажная, полка: {self._shelf}."


class EBook(Book):
    kind = "ebook"
    FORMATS = ("PDF", "EPUB", "FB2", "TXT")

    def __init__(self, *args, file_format: str = "PDF", file_path: str = "",
                 **kwargs):
        super().__init__(*args, **kwargs)
        file_format = (file_format or "PDF").strip().upper()
        if file_format not in self.FORMATS:
            raise ValidationError(
                f"Формат должен быть одним из: {', '.join(self.FORMATS)}.")
        self._format = file_format
        self._file_path = file_path or ""

    @property
    def detail(self): return self._format

    @property
    def file_path(self): return self._file_path

    def loan_days(self) -> int:
        return 30

    def extra_info(self) -> str:
        state = "файл прикреплён" if self._file_path else "файл не прикреплён"
        return f"Электронная, формат: {self._format}, {state}."


class Reader:
    def __init__(self, full_name: str, phone: str,
                 reader_id: Optional[int] = None, group_name: str = "",
                 archived: bool = False):
        self.id = reader_id
        self.full_name = validate_name(full_name)
        self.phone = validate_phone(phone)
        self.group_name = validate_group(group_name)
        self.archived = archived

    def describe(self) -> str:
        group = f", гр. {self.group_name}" if self.group_name else ""
        return f"[{self.id}] {self.full_name}{group}, тел.: {self.phone}"


class Loan:
    MAX_EXTENSIONS = 2

    def __init__(self, book_id: int, reader_id: int, issue_date: date,
                 due_date: date, return_date: Optional[date] = None,
                 loan_id: Optional[int] = None, extensions: int = 0):
        self.id = loan_id
        self.book_id = book_id
        self.reader_id = reader_id
        self.issue_date = issue_date
        self.due_date = due_date
        self.return_date = return_date
        self.extensions = extensions

    @classmethod
    def create(cls, book: Book, reader_id: int, today: date) -> "Loan":
        return cls(book.id, reader_id, today,
                   today + timedelta(days=book.loan_days()))

    def is_active(self) -> bool:
        return self.return_date is None

    def is_overdue(self, today: date) -> bool:
        return self.is_active() and today > self.due_date
