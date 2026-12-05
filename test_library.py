import csv
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from database import Database
from exceptions import (BookUnavailableError, DatabaseCorruptedError,
                        DatabaseError, DuplicateBookError, NotFoundError,
                        ValidationError)
from library import Library
from models import Book, EBook, PrintedBook, Reader
from validators import validate_isbn


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = Database(":memory:")
        self.lib = Library(self.db, files_dir=os.path.join(self.tmp, "files"))
        self.book_id = self.lib.add_book(
            PrintedBook("Война и мир", "Лев Толстой", 1869, "Роман", 2,
                        shelf="A-1"))
        self.ebook_id = self.lib.add_book(
            EBook("Изучаем Python", "Марк Лутц", 2019, "Программирование", 1,
                  file_format="pdf"))
        self.reader_id = self.lib.add_reader(
            Reader("Айдана Токтогулова", "+996 555 123 456"))

    def tearDown(self):
        self.db.close()

    def test_add_book_and_get(self):
        book = self.lib.get_book(self.book_id)
        self.assertEqual(book.title, "Война и мир")
        self.assertEqual(book.available, 2)

    def test_search_by_author_case_insensitive(self):
        found = self.lib.search_books("толстой")
        self.assertEqual([b.id for b in found], [self.book_id])

    def test_search_by_genre_and_available(self):
        self.assertEqual(len(self.lib.search_books(genre="программирование")), 1)
        self.lib.issue_book(self.ebook_id, self.reader_id)
        self.assertEqual(
            self.lib.search_books(genre="программирование",
                                  only_available=True), [])

    def test_invalid_year(self):
        with self.assertRaises(ValidationError):
            PrintedBook("Книга", "Автор", "abc", "Жанр")
        with self.assertRaises(ValidationError):
            PrintedBook("Книга", "Автор", 3000, "Жанр")

    def test_empty_title_and_bad_phone(self):
        with self.assertRaises(ValidationError):
            PrintedBook("   ", "Автор", 2000, "Жанр")
        with self.assertRaises(ValidationError):
            Reader("Иван Иванов", "12")

    def test_bad_ebook_format(self):
        with self.assertRaises(ValidationError):
            EBook("Книга", "Автор", 2000, "Жанр", file_format="EXE")

    def test_update_book(self):
        self.lib.update_book(self.book_id, title="Война и мир. Том 1")
        book = self.lib.get_book(self.book_id)
        self.assertEqual(book.title, "Война и мир. Том 1")
        self.assertEqual(book.author, "Лев Толстой")

    def test_persistence_in_file(self):
        path = os.path.join(self.tmp, "persist.db")
        db = Database(path)
        lib = Library(db)
        bid = lib.add_book(PrintedBook("Манас", "Эпос", 1995, "Эпос", 1))
        db.close()
        db2 = Database(path)
        self.assertEqual(Library(db2).get_book(bid).title, "Манас")
        db2.close()

    def test_issue_and_return(self):
        today = date(2026, 11, 1)
        loan = self.lib.issue_book(self.book_id, self.reader_id, today)
        self.assertEqual(loan.due_date, today + timedelta(days=14))
        self.assertEqual(self.lib.get_book(self.book_id).available, 1)
        self.lib.return_book(self.book_id, self.reader_id, today)
        self.assertEqual(self.lib.get_book(self.book_id).available, 2)

    def test_ebook_loan_period_is_longer(self):
        today = date(2026, 11, 1)
        loan = self.lib.issue_book(self.ebook_id, self.reader_id, today)
        self.assertEqual(loan.due_date, today + timedelta(days=30))

    def test_issue_unavailable_book(self):
        other = self.lib.add_reader(Reader("Эрлан Садыков", "+996700654321"))
        self.lib.issue_book(self.ebook_id, self.reader_id)
        with self.assertRaises(BookUnavailableError):
            self.lib.issue_book(self.ebook_id, other)

    def test_issue_same_book_twice_to_one_reader(self):
        self.lib.issue_book(self.book_id, self.reader_id)
        with self.assertRaises(ValidationError):
            self.lib.issue_book(self.book_id, self.reader_id)

    def test_return_without_loan(self):
        with self.assertRaises(NotFoundError):
            self.lib.return_book(self.book_id, self.reader_id)

    def test_unknown_book_or_reader(self):
        with self.assertRaises(NotFoundError):
            self.lib.get_book(999)
        with self.assertRaises(NotFoundError):
            self.lib.issue_book(self.book_id, 999)

    def test_overdue(self):
        self.lib.issue_book(self.book_id, self.reader_id, date(2026, 1, 1))
        self.assertEqual(len(self.lib.overdue_loans(date(2026, 3, 1))), 1)
        self.assertEqual(len(self.lib.overdue_loans(date(2026, 1, 10))), 0)

    def test_delete_book_on_hand_forbidden(self):
        self.lib.issue_book(self.book_id, self.reader_id)
        with self.assertRaises(ValidationError):
            self.lib.delete_book(self.book_id)

    def test_abstract_book_cannot_be_created(self):
        with self.assertRaises(TypeError):
            Book("Книга", "Автор", 2000, "Жанр")

    def test_polymorphism(self):
        self.assertEqual(self.lib.get_book(self.book_id).loan_days(), 14)
        self.assertEqual(self.lib.get_book(self.ebook_id).loan_days(), 30)

    def test_statistics(self):
        self.lib.issue_book(self.book_id, self.reader_id)
        s = self.lib.statistics()
        self.assertEqual((s["titles"], s["copies"], s["on_hand"]), (2, 3, 1))

    def test_duplicate_book_rejected(self):
        with self.assertRaises(DuplicateBookError) as ctx:
            self.lib.add_book(
                PrintedBook("ВОЙНА И МИР", "лев толстой", 1869, "Роман", 1))
        self.assertEqual(ctx.exception.existing_id, self.book_id)
        self.lib.add_book(
            EBook("Война и мир", "Лев Толстой", 1869, "Роман", 1))

    def test_duplicate_reader_rejected(self):
        with self.assertRaises(ValidationError):
            self.lib.add_reader(
                Reader("айдана токтогулова", "996 555 123 456"))

    def test_sort_by_year(self):
        years = [b.year for b in self.lib.list_books("year")]
        self.assertEqual(years, sorted(years))
        self.assertEqual(years, [1869, 2019])

    def test_delete_book_success(self):
        self.assertEqual(self.lib.delete_book(self.book_id), "deleted")
        with self.assertRaises(NotFoundError):
            self.lib.get_book(self.book_id)

    def test_upcoming_loans(self):
        self.lib.issue_book(self.book_id, self.reader_id, date(2026, 1, 1))
        self.assertEqual(len(self.lib.upcoming_loans(3, date(2026, 1, 13))), 1)
        self.assertEqual(len(self.lib.upcoming_loans(3, date(2026, 1, 5))), 0)
        self.assertEqual(len(self.lib.upcoming_loans(3, date(2026, 1, 16))), 0)

    def test_statistics_load_percent(self):
        self.assertEqual(self.lib.statistics()["load_percent"], 0)
        self.lib.issue_book(self.book_id, self.reader_id)
        self.assertEqual(self.lib.statistics()["load_percent"], 33)

    def test_sort_cyrillic_case_insensitive(self):
        self.lib.add_book(PrintedBook("апельсины", "Автор", 2000, "Роман", 1))
        titles = [b.title for b in self.lib.list_books("title")]
        self.assertEqual(titles[0], "апельсины")

    def test_update_book_to_duplicate_rejected(self):
        other = self.lib.add_book(
            PrintedBook("Анна Каренина", "Лев Толстой", 1869, "Роман", 1))
        with self.assertRaises(DuplicateBookError):
            self.lib.update_book(other, title="Война и мир")
        self.assertEqual(self.lib.get_book(other).title, "Анна Каренина")

    def test_add_copies(self):
        book = self.lib.change_copies(self.book_id, 3)
        self.assertEqual((book.copies, book.available), (5, 5))

    def test_remove_copies_limits(self):
        self.lib.issue_book(self.book_id, self.reader_id)
        with self.assertRaises(ValidationError):
            self.lib.change_copies(self.book_id, -2)
        book = self.lib.change_copies(self.book_id, -1)
        self.assertEqual((book.copies, book.available), (1, 0))
        with self.assertRaises(ValidationError):
            self.lib.change_copies(self.book_id, -1)

    def test_same_name_different_phone_allowed(self):
        other = self.lib.add_reader(
            Reader("Айдана Токтогулова", "+996 700 000 000"))
        self.assertNotEqual(other, self.reader_id)
        self.assertEqual(len(self.lib.find_same_name("айдана токтогулова")), 2)

    def test_name_with_digits_rejected(self):
        with self.assertRaises(ValidationError):
            Reader("Иван1 Иванов", "+996 555 000 111")
        with self.assertRaises(ValidationError):
            Reader("Иван", "+996 555 000 111")

    def test_phone_formats_equal(self):
        with self.assertRaises(ValidationError):
            self.lib.add_reader(Reader("Айдана Токтогулова", "996555123456"))

    def test_update_reader(self):
        reader = self.lib.update_reader(self.reader_id, group="ПОВТ-3-25")
        self.assertEqual(reader.group_name, "ПОВТ-3-25")
        self.assertEqual(reader.full_name, "Айдана Токтогулова")
        with self.assertRaises(ValidationError):
            self.lib.update_reader(self.reader_id, full_name="Аида 7")

    def test_archive_reader_rules(self):
        self.lib.issue_book(self.book_id, self.reader_id)
        with self.assertRaises(ValidationError):
            self.lib.archive_reader(self.reader_id)
        self.lib.return_book(self.book_id, self.reader_id)
        self.lib.archive_reader(self.reader_id)
        self.assertEqual(self.lib.list_readers(), [])
        self.assertEqual(len(self.lib.loan_history()), 1)

    def test_delete_book_keeps_history(self):
        self.lib.issue_book(self.book_id, self.reader_id)
        self.lib.return_book(self.book_id, self.reader_id)
        self.assertEqual(self.lib.delete_book(self.book_id), "archived")
        self.assertEqual([b.id for b in self.lib.list_books()], [self.ebook_id])
        history = self.lib.loan_history()
        self.assertEqual(history[0]["title"], "Война и мир")

    def test_db_check_available_not_above_copies(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.conn.execute(
                "UPDATE books SET available = copies + 1 WHERE id = ?",
                (self.book_id,))

    def test_concurrent_issue_last_copy(self):
        path = os.path.join(self.tmp, "concurrent.db")
        db0 = Database(path)
        lib0 = Library(db0)
        bid = lib0.add_book(PrintedBook("Книга", "Автор", 2000, "Роман", 1))
        r1 = lib0.add_reader(Reader("Иван Иванов", "+996 555 000 001"))
        r2 = lib0.add_reader(Reader("Пётр Петров", "+996 555 000 002"))
        db0.close()
        barrier = threading.Barrier(2)
        results = []

        def worker(reader_id):
            db = Database(path)
            lib = Library(db)
            barrier.wait()
            try:
                lib.issue_book(bid, reader_id)
                results.append("ok")
            except BookUnavailableError:
                results.append("unavailable")
            finally:
                db.close()

        threads = [threading.Thread(target=worker, args=(r,)) for r in (r1, r2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["ok", "unavailable"])
        db1 = Database(path)
        stats = Library(db1).statistics()
        db1.close()
        self.assertEqual((stats["on_hand"], stats["copies"]), (1, 1))

    def test_corrupted_database(self):
        path = os.path.join(self.tmp, "broken.db")
        with open(path, "wb") as fh:
            fh.write(b"this is not a sqlite database " * 200)
        with self.assertRaises(DatabaseCorruptedError):
            Database(path)

    def test_database_errors_wrapped(self):
        db = Database(":memory:")
        lib = Library(db)
        db.close()
        with self.assertRaises(DatabaseError):
            lib.list_books()

    def test_backup_and_restore(self):
        path = os.path.join(self.tmp, "main.db")
        db = Database(path)
        lib = Library(db)
        lib.add_book(PrintedBook("Первая", "Автор А", 2001, "Роман", 1))
        copy = db.backup()
        lib.add_book(PrintedBook("Вторая", "Автор Б", 2002, "Роман", 1))
        self.assertEqual(len(lib.list_books()), 2)
        db.restore(copy)
        self.assertEqual([b.title for b in lib.list_books()], ["Первая"])
        self.assertEqual(db.list_backups(), [copy])
        db.close()

    def test_attach_and_export_file(self):
        source = Path(self.tmp) / "sample.pdf"
        source.write_bytes(b"%PDF-1.4 demo")
        stored = self.lib.attach_file(self.ebook_id, str(source))
        self.assertTrue(stored.is_file())
        self.assertIn("файл прикреплён", self.lib.get_book(self.ebook_id).describe())
        opened = []
        self.lib.open_file(self.ebook_id, opener=opened.append)
        self.assertEqual(opened, [stored])
        copy = self.lib.export_file(self.ebook_id, os.path.join(self.tmp, "out"))
        self.assertEqual(copy.read_bytes(), b"%PDF-1.4 demo")

    def test_attach_file_rules(self):
        source = Path(self.tmp) / "sample.txt"
        source.write_text("demo", encoding="utf-8")
        with self.assertRaises(ValidationError):
            self.lib.attach_file(self.book_id, str(source))
        with self.assertRaises(ValidationError):
            self.lib.attach_file(self.ebook_id, str(source))
        with self.assertRaises(NotFoundError):
            self.lib.attach_file(self.ebook_id, os.path.join(self.tmp, "no.pdf"))
        with self.assertRaises(NotFoundError):
            self.lib.open_file(self.ebook_id, opener=lambda p: None)

    def test_isbn_validation_and_duplicate(self):
        self.assertEqual(validate_isbn("978-0-306-40615-7"), "9780306406157")
        self.assertEqual(validate_isbn("0-306-40615-2"), "0306406152")
        for bad in ("123", "9780306406158", "abcdefghij"):
            with self.assertRaises(ValidationError):
                validate_isbn(bad)
        self.lib.add_book(PrintedBook("Пример А", "Автор", 2001, "Роман", 1,
                                      isbn="978-0-306-40615-7"))
        with self.assertRaises(ValidationError):
            self.lib.add_book(PrintedBook("Пример Б", "Автор", 2002, "Роман", 1,
                                          isbn="9780306406157"))

    def test_inventory_number_assigned(self):
        self.assertEqual(self.lib.get_book(self.book_id).inventory, "ИНВ-00001")
        self.assertEqual(self.lib.get_book(self.ebook_id).inventory, "ИНВ-00002")
        found = self.lib.search_books("инв-00002")
        self.assertEqual([b.id for b in found], [self.ebook_id])

    def test_properties_read_only(self):
        book = self.lib.get_book(self.book_id)
        with self.assertRaises(AttributeError):
            book.title = "Другое название"
        with self.assertRaises(AttributeError):
            book.available = 100
        self.assertEqual(book.title, "Война и мир")

    def test_search_readers(self):
        self.lib.add_reader(Reader("Эрлан Садыков", "+996 700 654 321"))
        self.assertEqual(len(self.lib.search_readers("садыков")), 1)
        self.assertEqual(len(self.lib.search_readers("700 654")), 1)
        self.assertEqual(len(self.lib.search_readers("zzz")), 0)

    def test_extend_loan(self):
        self.lib.issue_book(self.book_id, self.reader_id, date(2026, 1, 1))
        loan = self.lib.extend_loan(self.book_id, self.reader_id, 7, date(2026, 1, 10))
        self.assertEqual(loan.due_date, date(2026, 1, 22))
        self.lib.extend_loan(self.book_id, self.reader_id, 7, date(2026, 1, 20))
        with self.assertRaises(ValidationError):
            self.lib.extend_loan(self.book_id, self.reader_id, 7, date(2026, 1, 25))

    def test_extend_overdue_forbidden(self):
        self.lib.issue_book(self.book_id, self.reader_id, date(2026, 1, 1))
        with self.assertRaises(ValidationError):
            self.lib.extend_loan(self.book_id, self.reader_id, 7, date(2026, 2, 1))

    def test_loan_history(self):
        self.lib.issue_book(self.book_id, self.reader_id, date(2026, 1, 1))
        self.lib.return_book(self.book_id, self.reader_id, date(2026, 1, 5))
        self.lib.issue_book(self.ebook_id, self.reader_id, date(2026, 1, 6))
        history = self.lib.loan_history(self.reader_id)
        self.assertEqual([h["title"] for h in history],
                         ["Изучаем Python", "Война и мир"])
        self.assertEqual(len(self.lib.loan_history(book_id=self.book_id)), 1)

    def test_popular_books(self):
        other = self.lib.add_reader(Reader("Эрлан Садыков", "+996 700 654 321"))
        self.lib.issue_book(self.book_id, self.reader_id)
        self.lib.issue_book(self.book_id, other)
        self.lib.issue_book(self.ebook_id, self.reader_id)
        top = self.lib.popular_books()
        self.assertEqual(top[0], ("Война и мир", "Лев Толстой", 2))
        self.assertEqual(top[1][2], 1)

    def test_period_report_and_csv(self):
        self.lib.issue_book(self.book_id, self.reader_id, date(2026, 1, 5))
        self.lib.return_book(self.book_id, self.reader_id, date(2026, 1, 9))
        self.lib.issue_book(self.ebook_id, self.reader_id, date(2026, 2, 5))
        report = self.lib.period_report(date(2026, 1, 1), date(2026, 1, 31))
        self.assertEqual((report["issued"], report["returned"],
                          report["not_returned"]), (1, 1, 0))
        path = os.path.join(self.tmp, "report.csv")
        rows = self.lib.export_loans_csv(path, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(rows, 2)
        with open(path, encoding="utf-8-sig", newline="") as fh:
            data = list(csv.reader(fh, delimiter=";"))
        self.assertEqual(len(data), 3)
        self.assertEqual(data[0][1], "Название")
        with self.assertRaises(ValidationError):
            self.lib.period_report(date(2026, 2, 1), date(2026, 1, 1))

    def test_group_and_publisher_saved(self):
        bid = self.lib.add_book(PrintedBook("Чистый код", "Роберт Мартин", 2008,
                                            "Программирование", 1,
                                            publisher="Питер"))
        self.assertEqual(self.lib.get_book(bid).publisher, "Питер")
        rid = self.lib.add_reader(Reader("Эрлан Садыков", "+996 700 654 321",
                                         group_name="ПИ-2-25"))
        self.assertEqual(self.lib.get_reader(rid).group_name, "ПИ-2-25")
        with self.assertRaises(ValidationError):
            Reader("Эрлан Садыков", "+996 700 654 321", group_name="ПИ 2/25")


if __name__ == "__main__":
    unittest.main()
