import re
from datetime import date, datetime

from exceptions import ValidationError

NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁёӨөҮүҢң\s.'’-]+$")
GROUP_RE = re.compile(r"^[A-Za-zА-Яа-я0-9-]+$")


def require_text(value: str, field: str, max_len: int = 150) -> str:
    value = (value or "").strip()
    if not value:
        raise ValidationError(f"Поле «{field}» не может быть пустым.")
    if len(value) > max_len:
        raise ValidationError(f"Поле «{field}» длиннее {max_len} символов.")
    return value


def optional_text(value: str, field: str, max_len: int = 100) -> str:
    value = (value or "").strip()
    if len(value) > max_len:
        raise ValidationError(f"Поле «{field}» длиннее {max_len} символов.")
    return value


def parse_int(value, field: str, min_value: int, max_value: int) -> int:
    try:
        number = int(str(value).strip())
    except ValueError:
        raise ValidationError(f"Поле «{field}» должно быть целым числом.")
    if not min_value <= number <= max_value:
        raise ValidationError(
            f"Поле «{field}» должно быть от {min_value} до {max_value}.")
    return number


def validate_year(value) -> int:
    return parse_int(value, "Год издания", 1000, date.today().year)


def validate_copies(value) -> int:
    return parse_int(value, "Количество экземпляров", 1, 1000)


def digits_of(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def validate_phone(value: str) -> str:
    if not 9 <= len(digits_of(value)) <= 12:
        raise ValidationError("Телефон должен содержать от 9 до 12 цифр.")
    return (value or "").strip()


def validate_name(value: str) -> str:
    value = require_text(value, "ФИО")
    if any(ch.isdigit() for ch in value):
        raise ValidationError("ФИО не должно содержать цифры.")
    if not NAME_RE.match(value):
        raise ValidationError(
            "ФИО может содержать только буквы, пробелы, точку, дефис и апостроф.")
    if len(value.split()) < 2:
        raise ValidationError("Укажите фамилию и имя.")
    return value


def validate_group(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) > 20 or not GROUP_RE.match(value):
        raise ValidationError(
            "Группа: до 20 символов, допустимы буквы, цифры и дефис.")
    return value


def validate_isbn(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    cleaned = raw.replace("-", "").replace(" ", "").upper()
    if len(cleaned) == 13 and cleaned.isdigit():
        total = sum(int(c) * (3 if i % 2 else 1)
                    for i, c in enumerate(cleaned[:12]))
        if (10 - total % 10) % 10 == int(cleaned[12]):
            return cleaned
    elif (len(cleaned) == 10 and cleaned[:9].isdigit()
          and (cleaned[9].isdigit() or cleaned[9] == "X")):
        last = 10 if cleaned[9] == "X" else int(cleaned[9])
        total = sum((10 - i) * int(c) for i, c in enumerate(cleaned[:9])) + last
        if total % 11 == 0:
            return cleaned
    raise ValidationError(
        "ISBN неверный: нужно 10 или 13 цифр с правильной контрольной цифрой.")


def parse_date(value: str) -> date:
    text = (value or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValidationError("Дата должна быть в формате ДД.ММ.ГГГГ.")
