"""Storage errors that callers can handle without depending on SQLite."""


class DatabaseError(RuntimeError):
    """The database could not complete an operation."""


class DataIntegrityError(DatabaseError):
    """A write would violate a database relationship or constraint."""


class RecordNotFoundError(DatabaseError):
    """An update targets a record that no longer exists."""

