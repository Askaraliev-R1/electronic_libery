import os
import sys
from datetime import date
from pathlib import Path

from database import Database
from exceptions import (DatabaseCorruptedError, DatabaseError,
                        DuplicateBookError, LibraryError)
from library import Library
from models import EBook, PrintedBook, Reader
from seed import load_demo_data
from validators import parse_date

RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"

GROUPS = [
    ("КНИГИ", [("1", "Показать каталог"), ("2", "Поиск книг"),
               ("3", "Добавить книгу"), ("4", "Изменить книгу"),
               ("5", "Удалить книгу"), ("14", "Изменить число экземпляров"),
               ("15", "Прикрепить файл книги"),
               ("16", "Открыть или сохранить файл")]),
    ("ЧИТАТЕЛИ", [("6", "Новый читатель"), ("7", "Список читателей"),
                  ("17", "Изменить данные читателя"),
                  ("18", "Архивировать читателя"), ("19", "Поиск читателей")]),
    ("ВЫДАЧА И ВОЗВРАТ", [("8", "Выдать книгу"), ("9", "Принять книгу"),
                          ("20", "Продлить срок возврата"),
                          ("10", "Книги на руках у читателя"),
                          ("11", "Просроченные выдачи"),
                          ("13", "Напоминания о сроках")]),
    ("ОТЧЁТЫ", [("21", "История выдач"), ("22", "Популярные книги"),
                ("23", "Отчёт за период и CSV"), ("12", "Статистика")]),
    ("СЕРВИС", [("24", "Создать резервную копию"),
                ("25", "Восстановить из копии"), ("0", "Выход")]),
]


def build_menu() -> str:
    lines = ["", "======= ЭЛЕКТРОННАЯ БИБЛИОТЕКА ======="]
    for title, items in GROUPS:
        lines.append(title)
        for i in range(0, len(items), 2):
            cells = [f"{n:>2}. {t}" for n, t in items[i:i + 2]]
            lines.append(("  " + cells[0].ljust(36) + (cells[1] if len(cells) > 1 else "")).rstrip())
    return "\n".join(lines) + "\n"


MENU = build_menu()


def ask(prompt: str) -> str:
    return input(prompt).strip()


def ask_int(prompt: str) -> int:
    value = ask(prompt)
    try:
        return int(value)
    except ValueError:
        raise LibraryError("Нужно ввести целое число.")


def ask_yes(prompt: str) -> bool:
    return ask(prompt).lower() in ("д", "да", "y", "yes")


def print_books(books) -> None:
    if not books:
        print("Ничего не найдено.")
    for book in books:
        print(book.describe())


def show_catalog(lib: Library) -> None:
    field = ask("Сортировать по (title/author/year) [title]: ") or "title"
    print_books(lib.list_books(field))


def search(lib: Library) -> None:
    query = ask("Название, автор, издательство, ISBN или инв. № (Enter — пропустить): ")
    genre = ask("Жанр (Enter — пропустить): ")
    only = ask("Только доступные? (д/н): ").lower() == "д"
    print_books(lib.search_books(query, genre, only))


def add_book(lib: Library) -> None:
    kind = ask("Тип книги: 1 — бумажная, 2 — электронная: ")
    title = ask("Название: ")
    author = ask("Автор: ")
    year = ask("Год издания: ")
    genre = ask("Жанр: ")
    copies = ask("Количество экземпляров: ")
    isbn = ask("ISBN (Enter — пропустить): ")
    publisher = ask("Издательство (Enter — пропустить): ")
    common = dict(isbn=isbn, publisher=publisher)
    if kind == "1":
        book = PrintedBook(title, author, year, genre, copies,
                           shelf=ask("Полка: "), **common)
    elif kind == "2":
        book = EBook(title, author, year, genre, copies,
                     file_format=ask("Формат (PDF/EPUB/FB2/TXT): "), **common)
    else:
        raise LibraryError("Неизвестный тип книги.")
    try:
        book_id = lib.add_book(book)
    except DuplicateBookError as err:
        print(f"Ошибка: {err}")
        if ask_yes("Добавить экземпляры к существующей книге? (д/н): "):
            updated = lib.change_copies(
                err.existing_id, ask_int("Сколько экземпляров добавить: "))
            print(f"Экземпляров стало: {updated.copies}.")
        return
    print(f"Книга добавлена, номер {book_id}, "
          f"инвентарный номер {lib.get_book(book_id).inventory}.")


def edit_book(lib: Library) -> None:
    book_id = ask_int("Номер книги: ")
    print("Enter — оставить без изменений.")
    book = lib.update_book(book_id, ask("Название: "), ask("Автор: "),
                           ask("Год: "), ask("Жанр: "), ask("ISBN: "),
                           ask("Издательство: "))
    print("Сохранено:", book.describe())


def delete_book(lib: Library) -> None:
    result = lib.delete_book(ask_int("Номер книги: "))
    if result == "archived":
        print("Книга убрана из каталога, история выдач сохранена.")
    else:
        print("Книга удалена.")


def change_copies(lib: Library) -> None:
    book_id = ask_int("Номер книги: ")
    delta = ask_int("Изменение (+N — добавить, -N — убрать): ")
    book = lib.change_copies(book_id, delta)
    print(f"Теперь экземпляров: {book.copies}, в наличии: {book.available}.")


def attach_file(lib: Library) -> None:
    book_id = ask_int("Номер электронной книги: ")
    path = lib.attach_file(book_id, ask("Путь к файлу: "))
    print(f"Файл прикреплён: {path.name}")


def open_file(lib: Library) -> None:
    book_id = ask_int("Номер электронной книги: ")
    mode = ask("1 — открыть, 2 — сохранить копию: ")
    if mode == "1":
        path = lib.open_file(book_id)
        print(f"Файл открыт в программе по умолчанию: {path.name}")
    elif mode == "2":
        folder = ask("Папка для копии [exports]: ") or "exports"
        print(f"Копия сохранена: {lib.export_file(book_id, folder)}")
    else:
        raise LibraryError("Нужно выбрать 1 или 2.")


def add_reader(lib: Library) -> None:
    name = ask("ФИО: ")
    group = ask("Группа (Enter — пропустить): ")
    phone = ask("Телефон: ")
    reader = Reader(name, phone, group_name=group)
    same = lib.find_same_name(reader.full_name)
    reader_id = lib.add_reader(reader)
    print(f"Читатель зарегистрирован, номер {reader_id}.")
    if same:
        print(f"Внимание: такое ФИО уже есть у читателя {same[0].id}. "
              "Проверьте, что это разные люди.")


def list_readers(lib: Library) -> None:
    for reader in lib.list_readers():
        print(reader.describe())


def edit_reader(lib: Library) -> None:
    reader_id = ask_int("Номер читателя: ")
    print("Enter — оставить без изменений.")
    reader = lib.update_reader(reader_id, ask("ФИО: "), ask("Телефон: "),
                               ask("Группа: "))
    print("Сохранено:", reader.describe())


def archive_reader(lib: Library) -> None:
    lib.archive_reader(ask_int("Номер читателя: "))
    print("Читатель перенесён в архив, история выдач сохранена.")


def search_readers(lib: Library) -> None:
    found = lib.search_readers(ask("ФИО или часть телефона: "))
    for reader in found:
        print(reader.describe())
    if not found:
        print("Читатели не найдены.")


def issue(lib: Library) -> None:
    loan = lib.issue_book(ask_int("Номер книги: "), ask_int("Номер читателя: "))
    print(f"Выдано. Вернуть до {loan.due_date:%d.%m.%Y}.")


def give_back(lib: Library) -> None:
    loan = lib.return_book(ask_int("Номер книги: "), ask_int("Номер читателя: "))
    late = (loan.return_date - loan.due_date).days
    print("Книга принята." + (f" Просрочка: {late} дн." if late > 0 else ""))


def extend(lib: Library) -> None:
    loan = lib.extend_loan(ask_int("Номер книги: "), ask_int("Номер читателя: "))
    print(f"Срок продлён до {loan.due_date:%d.%m.%Y} "
          f"(продлений: {loan.extensions} из {loan.MAX_EXTENSIONS}).")


def reader_loans(lib: Library) -> None:
    for loan in lib.reader_loans(ask_int("Номер читателя: ")):
        book = lib.get_book(loan.book_id)
        text = f"«{book.title}», вернуть до {loan.due_date:%d.%m.%Y}"
        if loan.is_overdue(date.today()):
            text = f"{RED}{text} — ПРОСРОЧЕНО{RESET}"
        print(text)
    print("— конец списка —")


def overdue(lib: Library) -> None:
    loans = lib.overdue_loans()
    for loan in loans:
        book, reader = lib.get_book(loan.book_id), lib.get_reader(loan.reader_id)
        days = (date.today() - loan.due_date).days
        print(f"{RED}«{book.title}» — {reader.full_name}, "
              f"срок {loan.due_date:%d.%m.%Y}, просрочено дней: {days}{RESET}")
    if not loans:
        print("Просроченных выдач нет.")


def upcoming(lib: Library) -> None:
    loans = lib.upcoming_loans()
    for loan in loans:
        book, reader = lib.get_book(loan.book_id), lib.get_reader(loan.reader_id)
        left = (loan.due_date - date.today()).days
        print(f"{YELLOW}«{book.title}» — {reader.full_name}, "
              f"вернуть до {loan.due_date:%d.%m.%Y} (осталось дней: {left}){RESET}")
    if not loans:
        print("В ближайшие 3 дня сроки возврата не наступают.")


def history(lib: Library) -> None:
    text = ask("Номер читателя (Enter — все): ")
    entries = lib.loan_history(int(text) if text else None)
    for e in entries:
        loan = e["loan"]
        back = (f"возвращена {loan.return_date:%d.%m.%Y}" if loan.return_date
                else "на руках")
        print(f"{loan.issue_date:%d.%m.%Y} «{e['title']}» — {e['reader']}: {back}")
    if not entries:
        print("История пуста.")


def popular(lib: Library) -> None:
    rows = lib.popular_books()
    for i, (title, author, count) in enumerate(rows, 1):
        print(f"{i}. «{title}» — {author}: выдач {count}")
    if not rows:
        print("Выдач пока не было.")


def report(lib: Library) -> None:
    start = parse_date(ask("Начало периода (ДД.ММ.ГГГГ): "))
    end = parse_date(ask("Конец периода (ДД.ММ.ГГГГ): "))
    data = lib.period_report(start, end)
    print(f"Выдано: {data['issued']}, возвращено: {data['returned']}, "
          f"не возвращено из выданных: {data['not_returned']}.")
    if data["issued"] and ask_yes("Сохранить в CSV для Excel? (д/н): "):
        path = ask("Имя файла [report.csv]: ") or "report.csv"
        lib.export_loans_csv(path, start, end)
        print(f"Отчёт сохранён: {path}")


def backup(lib: Library) -> None:
    print(f"Резервная копия создана: {lib.db.backup()}")


def restore(lib: Library) -> None:
    copies = lib.db.list_backups()
    if not copies:
        raise LibraryError("Резервных копий нет.")
    for i, path in enumerate(copies, 1):
        print(f"{i}. {path.name}")
    number = ask_int("Номер копии: ")
    if not 1 <= number <= len(copies):
        raise LibraryError("Нет копии с таким номером.")
    if ask_yes("Текущие данные будут заменены. Продолжить? (д/н): "):
        lib.db.restore(copies[number - 1])
        print("Данные восстановлены из копии.")


def stats(lib: Library) -> None:
    s = lib.statistics()
    print(f"Названий: {s['titles']}, экземпляров: {s['copies']}, "
          f"на руках: {s['on_hand']}, читателей: {s['readers']}")
    print(f"Загрузка фонда: {s['load_percent']}%")


def remind(lib: Library) -> None:
    late = len(lib.overdue_loans())
    soon = len(lib.upcoming_loans())
    if late:
        print(f"{RED}Внимание! Просроченных выдач: {late}.{RESET}")
    if soon:
        print(f"{YELLOW}Скоро срок возврата (3 дня): {soon}.{RESET}")


ACTIONS = {"1": show_catalog, "2": search, "3": add_book, "4": edit_book,
           "5": delete_book, "6": add_reader, "7": list_readers,
           "8": issue, "9": give_back, "10": reader_loans,
           "11": overdue, "12": stats, "13": upcoming, "14": change_copies,
           "15": attach_file, "16": open_file, "17": edit_reader,
           "18": archive_reader, "19": search_readers, "20": extend,
           "21": history, "22": popular, "23": report, "24": backup,
           "25": restore}


def open_database(db_path: str):
    try:
        return Database(db_path)
    except DatabaseCorruptedError as err:
        print(f"Ошибка: {err}")
        copies = sorted(Path(db_path).resolve().parent.joinpath("backups")
                        .glob("library_*.db"), reverse=True)
        if not copies:
            print("Резервных копий нет. Программа не может продолжить работу.")
            return None
        print(f"Найдена резервная копия: {copies[0].name}")
        if not ask_yes("Восстановить базу из неё? (д/н): "):
            return None
        broken = Path(db_path).with_suffix(".damaged")
        os.replace(db_path, broken)
        db = Database(db_path)
        db.restore(copies[0])
        print(f"База восстановлена. Повреждённый файл сохранён как {broken.name}.")
        return db
    except DatabaseError as err:
        print(f"Ошибка: {err}")
        return None


def main(db_path: str = "library.db") -> None:
    os.system("")
    db = open_database(db_path)
    if db is None:
        return
    lib = Library(db)
    try:
        if lib.statistics()["titles"] == 0:
            if ask_yes("База пуста. Загрузить демонстрационные данные? (д/н): "):
                load_demo_data(lib)
                print("Демонстрационные данные загружены.")
        remind(lib)
        while True:
            print(MENU)
            choice = ask("Выберите пункт: ")
            if choice == "0":
                print("До свидания!")
                break
            action = ACTIONS.get(choice)
            if action is None:
                print("Нет такого пункта меню.")
                continue
            try:
                action(lib)
            except LibraryError as err:
                print(f"Ошибка: {err}")
    except (KeyboardInterrupt, EOFError):
        print("\nЗавершение работы.")
    finally:
        db.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "library.db")
