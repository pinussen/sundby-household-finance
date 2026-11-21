"""Portable database values shared by the supported SQL backends."""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, String
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class NonemptyText(TypeDecorator[str]):
    """Use the same text limits even when SQLite ignores VARCHAR lengths."""

    impl = String
    cache_ok = True

    def __init__(self, max_length: int):
        self.max_length = max_length
        super().__init__(length=max_length)

    def process_bind_param(self, value: str | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > self.max_length
        ):
            raise ValueError("INVALID_TEXT")
        return value


class MinorAmount(TypeDecorator[int]):
    """Signed 64-bit integer minor units; never silently round a float."""

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value: int | None, dialect: Dialect) -> int | None:
        if value is None:
            return None
        if type(value) is not int or not -(2**63) <= value < 2**63:
            raise ValueError("INVALID_AMOUNT")
        return value


class UTCDateTime(TypeDecorator[datetime]):
    """Require an aware input and return an aware UTC instant on both backends.

    PostgreSQL stores a timezone-aware timestamp. SQLite stores the equivalent
    naive UTC value because its datetime representation has no timezone type.
    The result processor restores UTC explicitly; a bank date is a separate
    ``Date`` column and must not be passed to this type.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect):
        return dialect.type_descriptor(DateTime(timezone=dialect.name != "sqlite"))

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if (
            not isinstance(value, datetime)
            or value.tzinfo is None
            or value.utcoffset() is None
        ):
            raise ValueError("INVALID_TIMESTAMP")
        normalized = value.astimezone(UTC)
        return normalized.replace(tzinfo=None) if dialect.name == "sqlite" else normalized

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
