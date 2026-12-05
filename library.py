import csv
import functools
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import List, Optional

from database import Database
from exceptions import (BookUnavailableError, DatabaseError,
                        DuplicateBookError, NotFoundError, ValidationError)
from models import Book, EBook, Loan, PrintedBook, Reader
from validators import digits_of

SORT_FIELDS = {"title": "title", "author": "author", "year": "year"}


def open_with_system(path: Path) -> None:
    if sys.platform.startswith("win"):
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=True)
    else:
        subprocess.run(["xdg-open", str(path)], check=True)


def _guard(fn):
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except sqlite3.OperationalError as err:
            if "locked" in str(err).lower():
                raise DatabaseError(
                    "База данных занята другим экземпляром программы. "
                    "Повторите попытку позже.") from err
            raise DatabaseError(f"Ошибка базы данных: {err}") from err
        except sqlite3.Error as err:
            raise DatabaseError(f"Ошибка базы данных: {err}") from err
    return inner


def guard_database_errors(cls):
    for name, member in list(vars(cls).items()):
        if not name.startswith("_") and callable(member):
            setattr(cls, name, _guard(member))
    return cls


@guard_database_errors
class Library:
    def __init__(self, db: Database, files_dir=None):
        self.db = db
        if files_dir:
            self.files_dir = Path(files_dir)
        elif db.path == ":memory:":
            self.files_dir = Path(tempfile.mkdtemp())
        else:
            self.files_dir = Path(db.path).resolve().parent / "library_files"

    @staticmethod
    def _row_to_book(row) -> Book:
        common = dict(book_id=row["id"], copies=row["copies"],
                      available=row["available"], isbn=row["isbn"],
                      publisher=row["publisher"], inventory=row["inventory"])
        args = (row["title"], row["author"], row["year"], row["genre"])
        if row["kind"] == "ebook":
            return EBook(*args, file_format=row["detail"],
                         file_path=row["file_path"], **common)
        return PrintedBook(*args, shelf=row["detail"], **common)

    @staticmethod
    def _row_to_reader(row) -> Reader:
        return Reader(row["full_name"], row["phone"], row["id"],
                      group_name=row["group_name"],
                      archived=bool(row["archived"]))

    @staticmethod
    def _row_to_loan(row) -> Loan:
        ret = row["return_date"]
        return Loan(row["book_id"], row["reader_id"],
                    date.fromisoformat(row["issue_date"]),
                    date.fromisoformat(row["due_date"]),
                    date.fromisoformat(ret) if ret else None,
                    row["id"], row["extensions"])

    def _book_row(self, book_id: int):
        row = self.db.conn.execute(
            "SELECT * FROM books WHERE id = ? AND archived = 0",
            (book_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Книга с номером {book_id} не найдена.")
        return row

    def _reader_row(self, reader_id: int):
        row = self.db.conn.execute(
            "SELECT * FROM readers WHERE id = ? AND archived = 0",
            (reader_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"Читатель с номером {reader_id} не найден.")
        return row

    def _check_duplicate_book(self, book: Book, exclude_id=None) -> None:
        rows = self.db.conn.execute(
            "SELECT id, title, author FROM books "
            "WHERE kind = ? AND year = ? AND archived = 0",
            (book.kind, book.year)).fetchall()
        for row in rows:
            if (row["id"] != exclude_id
                    and row["title"].lower() == book.title.lower()
                    and row["author"].lower() == book.author.lower()):
                raise DuplicateBookError(
                    f"Такая книга уже есть в каталоге (номер {row['id']}).",
                    row["id"])
        if book.isbn:
            row = self.db.conn.execute(
                "SELECT id FROM books WHERE isbn = ? AND archived = 0 "
                "AND id IS NOT ?", (book.isbn, exclude_id)).fetchone()
            if row:
                raise ValidationError(
                    f"Книга с таким ISBN уже есть в каталоге (номер {row['id']}).")

    def add_book(self, book: Book) -> int:
        with self.db.transaction() as conn:
            self._check_duplicate_book(book)
            cur = conn.execute(
                "INSERT INTO books (kind, title, author, year, genre, copies,"
                " available, detail, isbn, publisher, file_path) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (book.kind, book.title, book.author, book.year, book.genre,
                 book.copies, book.available, book.detail, book.isbn,
                 book.publisher, book.file_path))
            book_id = cur.lastrowid
            conn.execute("UPDATE books SET inventory = ? WHERE id = ?",
                         (f"ИНВ-{book_id:05d}", book_id))
        return book_id

    def get_book(self, book_id: int) -> Book:
        return self._row_to_book(self._book_row(book_id))

    def update_book(self, book_id: int, title=None, author=None, year=None,
                    genre=None, isbn=None, publisher=None) -> Book:
        old = self.get_book(book_id)
        extra = ({"shelf": old.detail} if old.kind == "printed"
                 else {"file_format": old.detail, "file_path": old.file_path})
        new = type(old)(
            title or old.title, author or old.author,
            year if year not in (None, "") else old.year,
            genre or old.genre, old.copies, old.available, old.id,
            isbn=isbn if isbn else old.isbn,
            publisher=publisher if publisher else old.publisher,
            inventory=old.inventory, **extra)
        with self.db.transaction() as conn:
            self._check_duplicate_book(new, exclude_id=book_id)
            conn.execute(
                "UPDATE books SET title=?, author=?, year=?, genre=?, "
                "isbn=?, publisher=? WHERE id=?",
                (new.title, new.author, new.year, new.genre, new.isbn,
                 new.publisher, book_id))
        return new

    def change_copies(self, book_id: int, delta: int) -> Book:
        if delta == 0:
            raise ValidationError("Изменение должно быть не равно нулю.")
        with self.db.transaction() as conn:
            row = self._book_row(book_id)
            if delta > 0:
                if row["copies"] + delta > 1000:
                    raise ValidationError(
                        "Общее количество экземпляров не может быть больше 1000.")
                conn.execute(
                    "UPDATE books SET copies = copies + ?, "
                    "available = available + ? WHERE id = ?",
                    (delta, delta, book_id))
            else:
                n = -delta
                on_hand = row["copies"] - row["available"]
                if n > row["available"]:
                    raise ValidationError(
                        f"Нельзя убрать {n} экз.: свободно {row['available']}, "
                        f"на руках {on_hand}.")
                if row["copies"] - n < 1:
                    raise ValidationError(
                        "Нельзя убрать все экземпляры: удалите книгу.")
                conn.execute(
                    "UPDATE books SET copies = copies - ?, "
                    "available = available - ? WHERE id = ?",
                    (n, n, book_id))
        return self.get_book(book_id)

    def delete_book(self, book_id: int) -> str:
        with self.db.transaction() as conn:
            self._book_row(book_id)
            active = conn.execute(
                "SELECT COUNT(*) FROM loans WHERE book_id = ? "
                "AND return_date IS NULL", (book_id,)).fetchone()[0]
            if active:
                raise ValidationError(
                    "Нельзя удалить книгу: часть экземпляров на руках.")
            history = conn.execute(
                "SELECT COUNT(*) FROM loans WHERE book_id = ?",
                (book_id,)).fetchone()[0]
            if history:
                conn.execute("UPDATE books SET archived = 1 WHERE id = ?",
                             (book_id,))
                return "archived"
            conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
            return "deleted"

    def list_books(self, sort_by: str = "title") -> List[Book]:
        column = SORT_FIELDS.get(sort_by, "title")
        rows = self.db.conn.execute(
            f"SELECT * FROM books WHERE archived = 0 ORDER BY {column}"
        ).fetchall()
        books = [self._row_to_book(r) for r in rows]

        def key(book: Book):
            value = getattr(book, column)
            return value.lower() if isinstance(value, str) else value

        return sorted(books, key=key)

    def search_books(self, query: str = "", genre: str = "",
                     only_available: bool = False) -> List[Book]:
        query = query.strip().lower()
        genre = genre.strip().lower()
        digits = digits_of(query)
        result = []
        for book in self.list_books("title"):
            if query:
                fields = (book.title, book.author, book.publisher,
                          book.inventory)
                found = any(query in f.lower() for f in fields)
                if not found and len(digits) >= 5:
                    found = digits in book.isbn
                if not found:
                    continue
            if genre and book.genre.lower() != genre:
                continue
            if only_available and not book.is_available():
                continue
            result.append(book)
        return result

    def _stored_file(self, book: Book) -> Path:
        if book.kind != "ebook":
            raise ValidationError("Файлы есть только у электронных книг.")
        if not book.file_path:
            raise NotFoundError("К этой книге файл не прикреплён.")
        path = self.files_dir / book.file_path
        if not path.is_file():
            raise NotFoundError(f"Файл не найден на диске: {path}")
        return path

    def attach_file(self, book_id: int, source_path: str) -> Path:
        book = self.get_book(book_id)
        if book.kind != "ebook":
            raise ValidationError(
                "Файл можно прикрепить только к электронной книге.")
        source = Path(str(source_path).strip().strip('"'))
        if not source.is_file():
            raise NotFoundError(f"Файл не найден: {source}")
        ext = source.suffix.lstrip(".").upper()
        if ext != book.detail:
            raise ValidationError(
                f"Формат файла ({ext or 'не определён'}) не совпадает "
                f"с форматом книги ({book.detail}).")
        self.files_dir.mkdir(parents=True, exist_ok=True)
        target = self.files_dir / f"{book_id}_{source.name}"
        shutil.copy2(source, target)
        with self.db.transaction() as conn:
            conn.execute("UPDATE books SET file_path = ? WHERE id = ?",
                         (target.name, book_id))
        return target

    def open_file(self, book_id: int, opener=None) -> Path:
        path = self._stored_file(self.get_book(book_id))
        (opener or open_with_system)(path)
        return path

    def export_file(self, book_id: int, dest_dir) -> Path:
        path = self._stored_file(self.get_book(book_id))
        folder = Path(dest_dir)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / path.name
        shutil.copy2(path, target)
        return target

    def _check_duplicate_reader(self, reader: Reader, exclude_id=None) -> None:
        digits = digits_of(reader.phone)
        for row in self.db.conn.execute(
                "SELECT * FROM readers WHERE archived = 0"):
            if (row["id"] != exclude_id
                    and row["full_name"].lower() == reader.full_name.lower()
                    and digits_of(row["phone"]) == digits):
                raise ValidationError(
                    "Читатель с такими ФИО и телефоном уже зарегистрирован "
                    f"(номер {row['id']}).")

    def add_reader(self, reader: Reader) -> int:
        with self.db.transaction() as conn:
            self._check_duplicate_reader(reader)
            cur = conn.execute(
                "INSERT INTO readers (full_name, phone, group_name) "
                "VALUES (?, ?, ?)",
                (reader.full_name, reader.phone, reader.group_name))
            return cur.lastrowid

    def find_same_name(self, full_name: str) -> List[Reader]:
        name = full_name.strip().lower()
        return [r for r in self.list_readers() if r.full_name.lower() == name]

    def get_reader(self, reader_id: int) -> Reader:
        return self._row_to_reader(self._reader_row(reader_id))

    def update_reader(self, reader_id: int, full_name=None, phone=None,
                      group=None) -> Reader:
        old = self.get_reader(reader_id)
        new = Reader(full_name or old.full_name, phone or old.phone,
                     reader_id, group if group else old.group_name)
        with self.db.transaction() as conn:
            self._check_duplicate_reader(new, exclude_id=reader_id)
            conn.execute(
                "UPDATE readers SET full_name=?, phone=?, group_name=? "
                "WHERE id=?",
                (new.full_name, new.phone, new.group_name, reader_id))
        return new

    def archive_reader(self, reader_id: int) -> None:
        with self.db.transaction() as conn:
            self._reader_row(reader_id)
            active = conn.execute(
                "SELECT COUNT(*) FROM loans WHERE reader_id = ? "
                "AND return_date IS NULL", (reader_id,)).fetchone()[0]
            if active:
                raise ValidationError(
                    f"Нельзя архивировать читателя: на руках книг — {active}.")
            conn.execute("UPDATE readers SET archived = 1 WHERE id = ?",
                         (reader_id,))

    def list_readers(self) -> List[Reader]:
        rows = self.db.conn.execute(
            "SELECT * FROM readers WHERE archived = 0").fetchall()
        return sorted((self._row_to_reader(r) for r in rows),
                      key=lambda r: r.full_name.lower())

    def search_readers(self, query: str) -> List[Reader]:
        text = query.strip().lower()
        digits = digits_of(query)
        result = []
        for reader in self.list_readers():
            if not text:
                result.append(reader)
            elif text in reader.full_name.lower():
                result.append(reader)
            elif len(digits) >= 3 and digits in digits_of(reader.phone):
                result.append(reader)
        return result

    def issue_book(self, book_id: int, reader_id: int,
                   today: Optional[date] = None) -> Loan:
        today = today or date.today()
        with self.db.transaction() as conn:
            book = self._row_to_book(self._book_row(book_id))
            self._reader_row(reader_id)
            same = conn.execute(
                "SELECT 1 FROM loans WHERE book_id = ? AND reader_id = ? "
                "AND return_date IS NULL", (book_id, reader_id)).fetchone()
            if same:
                raise ValidationError("Эта книга уже выдана данному читателю.")
            loan = Loan.create(book, reader_id, today)
            cur = conn.execute(
                "UPDATE books SET available = available - 1 "
                "WHERE id = ? AND available > 0", (book_id,))
            if cur.rowcount == 0:
                raise BookUnavailableError(
                    f"Свободных экземпляров «{book.title}» нет.")
            cur = conn.execute(
                "INSERT INTO loans (book_id, reader_id, issue_date, due_date)"
                " VALUES (?, ?, ?, ?)",
                (book_id, reader_id, today.isoformat(),
                 loan.due_date.isoformat()))
            loan.id = cur.lastrowid
        return loan

    def return_book(self, book_id: int, reader_id: int,
                    today: Optional[date] = None) -> Loan:
        today = today or date.today()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM loans WHERE book_id = ? AND reader_id = ? "
                "AND return_date IS NULL", (book_id, reader_id)).fetchone()
            if row is None:
                raise NotFoundError("Активной выдачи с такими данными нет.")
            cur = conn.execute(
                "UPDATE books SET available = available + 1 "
                "WHERE id = ? AND available < copies", (book_id,))
            if cur.rowcount == 0:
                raise ValidationError("Все экземпляры уже в библиотеке.")
            conn.execute("UPDATE loans SET return_date = ? WHERE id = ?",
                         (today.isoformat(), row["id"]))
        loan = self._row_to_loan(row)
        loan.return_date = today
        return loan

    def extend_loan(self, book_id: int, reader_id: int, days: int = 7,
                    today: Optional[date] = None) -> Loan:
        today = today or date.today()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM loans WHERE book_id = ? AND reader_id = ? "
                "AND return_date IS NULL", (book_id, reader_id)).fetchone()
            if row is None:
                raise NotFoundError("Активной выдачи с такими данными нет.")
            loan = self._row_to_loan(row)
            if today > loan.due_date:
                raise ValidationError(
                    "Нельзя продлить просроченную выдачу: сначала верните книгу.")
            if loan.extensions >= Loan.MAX_EXTENSIONS:
                raise ValidationError(
                    f"Срок уже продлевался {Loan.MAX_EXTENSIONS} раза.")
            loan.due_date += timedelta(days=days)
            loan.extensions += 1
            conn.execute(
                "UPDATE loans SET due_date = ?, extensions = ? WHERE id = ?",
                (loan.due_date.isoformat(), loan.extensions, loan.id))
        return loan

    def reader_loans(self, reader_id: int, active_only: bool = True
                     ) -> List[Loan]:
        self.get_reader(reader_id)
        sql = "SELECT * FROM loans WHERE reader_id = ?"
        if active_only:
            sql += " AND return_date IS NULL"
        rows = self.db.conn.execute(sql + " ORDER BY issue_date",
                                    (reader_id,)).fetchall()
        return [self._row_to_loan(r) for r in rows]

    def overdue_loans(self, today: Optional[date] = None) -> List[Loan]:
        today = today or date.today()
        rows = self.db.conn.execute(
            "SELECT * FROM loans WHERE return_date IS NULL "
            "AND due_date < ? ORDER BY due_date",
            (today.isoformat(),)).fetchall()
        return [self._row_to_loan(r) for r in rows]

    def upcoming_loans(self, days: int = 3,
                       today: Optional[date] = None) -> List[Loan]:
        today = today or date.today()
        limit = today + timedelta(days=days)
        rows = self.db.conn.execute(
            "SELECT * FROM loans WHERE return_date IS NULL "
            "AND due_date >= ? AND due_date <= ? ORDER BY due_date",
            (today.isoformat(), limit.isoformat())).fetchall()
        return [self._row_to_loan(r) for r in rows]

    def loan_history(self, reader_id: Optional[int] = None,
                     book_id: Optional[int] = None) -> list:
        sql = ("SELECT l.*, b.title AS title, b.author AS author, "
               "r.full_name AS reader, r.group_name AS grp "
               "FROM loans l JOIN books b ON b.id = l.book_id "
               "JOIN readers r ON r.id = l.reader_id WHERE 1 = 1")
        params: list = []
        if reader_id is not None:
            sql += " AND l.reader_id = ?"
            params.append(reader_id)
        if book_id is not None:
            sql += " AND l.book_id = ?"
            params.append(book_id)
        rows = self.db.conn.execute(
            sql + " ORDER BY l.issue_date DESC, l.id DESC", params).fetchall()
        return [{"loan": self._row_to_loan(r), "title": r["title"],
                 "author": r["author"], "reader": r["reader"],
                 "group": r["grp"]} for r in rows]

    def popular_books(self, limit: int = 5) -> list:
        rows = self.db.conn.execute(
            "SELECT b.title AS title, b.author AS author, COUNT(l.id) AS cnt "
            "FROM loans l JOIN books b ON b.id = l.book_id "
            "GROUP BY b.id ORDER BY cnt DESC, b.title LIMIT ?",
            (limit,)).fetchall()
        return [(r["title"], r["author"], r["cnt"]) for r in rows]

    def period_report(self, start: date, end: date) -> dict:
        if start > end:
            raise ValidationError("Начало периода позже его конца.")
        q = self.db.conn.execute
        s, e = start.isoformat(), end.isoformat()
        rows = q("SELECT l.*, b.title AS title, b.author AS author, "
                 "r.full_name AS reader, r.group_name AS grp "
                 "FROM loans l JOIN books b ON b.id = l.book_id "
                 "JOIN readers r ON r.id = l.reader_id "
                 "WHERE l.issue_date BETWEEN ? AND ? "
                 "ORDER BY l.issue_date, l.id", (s, e)).fetchall()
        returned = q("SELECT COUNT(*) FROM loans WHERE return_date "
                     "BETWEEN ? AND ?", (s, e)).fetchone()[0]
        return {
            "issued": len(rows),
            "returned": returned,
            "not_returned": sum(1 for r in rows if r["return_date"] is None),
            "rows": rows,
        }

    def export_loans_csv(self, path, start: date, end: date) -> int:
        report = self.period_report(start, end)
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh, delimiter=";")
            writer.writerow(["Дата выдачи", "Название", "Автор", "Читатель",
                             "Группа", "Срок возврата", "Дата возврата"])
            for r in report["rows"]:
                writer.writerow([r["issue_date"], r["title"], r["author"],
                                 r["reader"], r["grp"], r["due_date"],
                                 r["return_date"] or ""])
        return report["issued"]

    def statistics(self) -> dict:
        q = self.db.conn.execute
        copies = q("SELECT COALESCE(SUM(copies), 0) FROM books "
                   "WHERE archived = 0").fetchone()[0]
        on_hand = q("SELECT COUNT(*) FROM loans "
                    "WHERE return_date IS NULL").fetchone()[0]
        return {
            "titles": q("SELECT COUNT(*) FROM books "
                        "WHERE archived = 0").fetchone()[0],
            "copies": copies,
            "on_hand": on_hand,
            "readers": q("SELECT COUNT(*) FROM readers "
                         "WHERE archived = 0").fetchone()[0],
            "load_percent": round(on_hand * 100 / copies) if copies else 0,
        }
