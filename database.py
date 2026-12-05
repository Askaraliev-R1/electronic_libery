import contextlib
import sqlite3
from datetime import datetime
from pathlib import Path

from exceptions import (DatabaseCorruptedError, DatabaseError,
                        NotFoundError)

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    kind      TEXT    NOT NULL CHECK (kind IN ('printed', 'ebook')),
    title     TEXT    NOT NULL,
    author    TEXT    NOT NULL,
    year      INTEGER NOT NULL,
    genre     TEXT    NOT NULL,
    copies    INTEGER NOT NULL CHECK (copies > 0),
    available INTEGER NOT NULL CHECK (available >= 0),
    detail    TEXT    NOT NULL DEFAULT '',
    isbn      TEXT    NOT NULL DEFAULT '',
    publisher TEXT    NOT NULL DEFAULT '',
    inventory TEXT,
    file_path TEXT    NOT NULL DEFAULT '',
    archived  INTEGER NOT NULL DEFAULT 0,
    CHECK (available <= copies)
);
CREATE TABLE IF NOT EXISTS readers (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name  TEXT NOT NULL,
    phone      TEXT NOT NULL,
    group_name TEXT NOT NULL DEFAULT '',
    archived   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS loans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id     INTEGER NOT NULL REFERENCES books(id),
    reader_id   INTEGER NOT NULL REFERENCES readers(id),
    issue_date  TEXT NOT NULL,
    due_date    TEXT NOT NULL,
    return_date TEXT,
    extensions  INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_books_inventory
    ON books(inventory) WHERE inventory IS NOT NULL;
"""

ADDED_COLUMNS = {
    "books": [("isbn", "TEXT NOT NULL DEFAULT ''"),
              ("publisher", "TEXT NOT NULL DEFAULT ''"),
              ("inventory", "TEXT"),
              ("file_path", "TEXT NOT NULL DEFAULT ''"),
              ("archived", "INTEGER NOT NULL DEFAULT 0")],
    "readers": [("group_name", "TEXT NOT NULL DEFAULT ''"),
                ("archived", "INTEGER NOT NULL DEFAULT 0")],
    "loans": [("extensions", "INTEGER NOT NULL DEFAULT 0")],
}


class Database:
    def __init__(self, path: str = "library.db", timeout: float = 10.0):
        self.path = path
        try:
            self.conn = sqlite3.connect(path, timeout=timeout,
                                        isolation_level=None)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            if not self._is_healthy(self.conn):
                raise DatabaseCorruptedError(
                    "Проверка целостности базы данных не пройдена.")
            self.conn.executescript(SCHEMA)
            self._migrate()
        except DatabaseError:
            raise
        except sqlite3.OperationalError as err:
            raise DatabaseError(f"Не удалось открыть базу данных: {err}") from err
        except sqlite3.DatabaseError as err:
            raise DatabaseCorruptedError(
                f"Файл базы данных повреждён: {err}") from err

    @staticmethod
    def _is_healthy(conn: sqlite3.Connection) -> bool:
        return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    def _migrate(self) -> None:
        for table, columns in ADDED_COLUMNS.items():
            have = {r["name"] for r in
                    self.conn.execute(f"PRAGMA table_info({table})")}
            for name, definition in columns:
                if name not in have:
                    self.conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

    @contextlib.contextmanager
    def transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    def _base_dir(self) -> Path:
        if self.path == ":memory:":
            return Path.cwd()
        return Path(self.path).resolve().parent

    def backup(self, dest_dir=None) -> Path:
        folder = Path(dest_dir) if dest_dir else self._base_dir() / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"library_{datetime.now():%Y%m%d_%H%M%S}.db"
        dest = sqlite3.connect(target)
        try:
            self.conn.backup(dest)
        finally:
            dest.close()
        return target

    def list_backups(self, folder=None) -> list:
        folder = Path(folder) if folder else self._base_dir() / "backups"
        if not folder.is_dir():
            return []
        return sorted(folder.glob("library_*.db"), reverse=True)

    def restore(self, source) -> None:
        source = Path(source)
        if not source.is_file():
            raise NotFoundError(f"Файл резервной копии не найден: {source}")
        src = sqlite3.connect(source)
        try:
            if not self._is_healthy(src):
                raise DatabaseCorruptedError("Резервная копия повреждена.")
            src.backup(self.conn)
        except sqlite3.DatabaseError as err:
            raise DatabaseCorruptedError(
                f"Файл не является резервной копией базы: {err}") from err
        finally:
            src.close()
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._migrate()

    def close(self) -> None:
        self.conn.close()
