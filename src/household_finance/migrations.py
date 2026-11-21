"""Explicit schema upgrades; migration resources ship with the package."""

from importlib.resources import as_file, files

from alembic import command
from alembic.config import Config
from .database import Database, DatabaseError


def upgrade_database(database: Database) -> None:
    """Apply the shared migration chain using an existing safe connection.

    The connection URL never passes through an ini file, command argument, or
    Alembic log configuration. Schema changes are an explicit administrator
    operation, not a side effect of opening the app or checking connectivity.
    """
    try:
        with as_file(files("household_finance").joinpath("alembic")) as path:
            config = Config()
            config.set_main_option("script_location", str(path).replace("%", "%%"))
            with database.engine.begin() as connection:
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
    except Exception:
        raise DatabaseError("DATABASE_MIGRATION_FAILED") from None
