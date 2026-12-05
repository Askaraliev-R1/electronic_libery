from library import Library
from models import EBook, PrintedBook, Reader


def load_demo_data(lib: Library) -> None:
    books = [
        PrintedBook("Война и мир", "Лев Толстой", 1869, "Роман", 3, shelf="A-1"),
        PrintedBook("Преступление и наказание", "Фёдор Достоевский", 1866,
                    "Роман", 2, shelf="A-2"),
        PrintedBook("Мастер и Маргарита", "Михаил Булгаков", 1967, "Роман", 2,
                    shelf="A-3"),
        PrintedBook("Манас", "Народный эпос", 1995, "Эпос", 2, shelf="B-1"),
        PrintedBook("Белый пароход", "Чингиз Айтматов", 1970, "Повесть", 1,
                    shelf="B-2"),
        PrintedBook("Джамиля", "Чингиз Айтматов", 1958, "Повесть", 2,
                    shelf="B-2"),
        EBook("Python. К вершинам мастерства", "Лучано Рамальо", 2016,
              "Программирование", 5, file_format="PDF",
              publisher="ДМК Пресс"),
        EBook("Изучаем Python", "Марк Лутц", 2019, "Программирование", 5,
              file_format="EPUB", publisher="Символ-Плюс"),
        EBook("Чистый код", "Роберт Мартин", 2008, "Программирование", 3,
              file_format="PDF", publisher="Питер"),
        EBook("Три товарища", "Эрих Мария Ремарк", 1936, "Роман", 2,
              file_format="FB2"),
    ]
    for b in books:
        lib.add_book(b)
    for name, phone, group in [
            ("Айдана Токтогулова", "+996 555 123 456", "ПОВТ-3-25"),
            ("Эрлан Садыков", "+996 700 654 321", "ПИ-2-25"),
            ("Мээрим Асанова", "+996 770 111 222", "АСОИ-1-25")]:
        lib.add_reader(Reader(name, phone, group_name=group))
