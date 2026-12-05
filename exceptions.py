class LibraryError(Exception):
    pass


class ValidationError(LibraryError):
    pass


class DuplicateBookError(ValidationError):
    def __init__(self, message: str, existing_id: int):
        super().__init__(message)
        self.existing_id = existing_id


class NotFoundError(LibraryError):
    pass


class BookUnavailableError(LibraryError):
    pass


class DatabaseError(LibraryError):
    pass


class DatabaseCorruptedError(DatabaseError):
    pass
