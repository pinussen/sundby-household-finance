"""One transaction boundary for local SQLite and private PostgreSQL."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from pathlib import Path
from typing import Protocol

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, URL
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session


class _NoDatabaseDiagnostics(logging.Filter):
    """Raw SQLAlchemy records can contain rows or connection exceptions."""

    def filter(self, _record: logging.LogRecord) -> bool:
        return False


_DATABASE_LOG_FILTER = _NoDatabaseDiagnostics()


class DatabaseSettings(Protocol):
    database_url: URL
    data_dir: Path

    def prepare_runtime(self) -> None: ...


class DatabaseError(RuntimeError):
    """A safe public error: no connection string, SQL text, or row values."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class Database:
    def __init__(self, engine: Engine, *, runtime_dir: Path | None = None):
        # Direct engine access is a low-level API. The application should use
        # session() and upgrade_database() to keep public errors neutral.
        self.engine = engine
        # A PostgreSQL installation also needs private local application files.
        # This path comes from validated Settings, never from an upload.
        self.runtime_dir = runtime_dir

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Commit a complete operation, or roll it back on any exception."""
        try:
            with Session(self.engine, expire_on_commit=False) as session:
                with session.begin():
                    yield session
        except SQLAlchemyError:
            raise DatabaseError("DATABASE_OPERATION_FAILED") from None

    def close(self) -> None:
        try:
            self.engine.dispose()
        except SQLAlchemyError:
            raise DatabaseError("DATABASE_CLOSE_FAILED") from None


def create_database(settings: DatabaseSettings) -> Database:
    """Prepare private runtime storage and an engine, without creating a schema."""
    settings.prepare_runtime()
    backend = settings.database_url.drivername
    if backend not in {"sqlite", "sqlite+pysqlite", "postgresql+psycopg"}:
        raise DatabaseError("UNSUPPORTED_DATABASE_BACKEND")

    connect_args = (
        {"autocommit": False, "timeout": 5.0}
        if settings.database_url.get_backend_name() == "sqlite"
        else {"connect_timeout": 5}
    )
    try:
        engine = create_engine(
            settings.database_url,
            connect_args=connect_args,
            echo=False,
            echo_pool=False,
            logging_name="household_finance",
            pool_logging_name="household_finance",
            hide_parameters=True,
            pool_pre_ping=True,
        )
    except ImportError:
        raise DatabaseError("DATABASE_DRIVER_UNAVAILABLE") from None
    except SQLAlchemyError:
        raise DatabaseError("DATABASE_CONFIGURATION_ERROR") from None

    # hide_parameters covers bind values, not DEBUG result rows. Apply the
    # filter to the emitting loggers: ancestor filters do not see propagated
    # records. Fixed names also protect pool recreation and engine echo changes,
    # while leaving other applications' SQLAlchemy logging alone. Install before
    # the first connection. Public errors remain neutral DatabaseError codes.
    engine.logger.addFilter(_DATABASE_LOG_FILTER)
    engine.pool.logger.addFilter(_DATABASE_LOG_FILTER)

    if engine.dialect.name == "sqlite":
        # sqlite3's modern transaction control requires Python >= 3.12. Run the
        # pragma outside its transaction, then restore the original mode.
        @event.listens_for(engine, "connect")
        def _configure_sqlite(connection, _record):
            previous = connection.autocommit
            connection.autocommit = True
            try:
                cursor = connection.cursor()
                try:
                    cursor.execute("PRAGMA foreign_keys=ON")
                finally:
                    cursor.close()
            finally:
                connection.autocommit = previous

    return Database(engine, runtime_dir=settings.data_dir)
