"""Small administrative entry point; no HTTP listener or financial output."""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

from household_finance.config import ConfigurationError, Settings
from household_finance.database import DatabaseError, create_database
from household_finance.migrations import upgrade_database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Household finance database tools")
    parser.add_argument("command", choices=["db-upgrade", "db-check"])
    args = parser.parse_args(argv)
    database = None
    result = 0
    try:
        settings = Settings.from_env()
        database = create_database(settings)
        if args.command == "db-upgrade":
            upgrade_database(database)
            print("DATABASE_SCHEMA_READY")
        else:
            with database.session() as session:
                session.execute(text("SELECT 1"))
            print("DATABASE_CONNECTION_OK")
    except (ConfigurationError, DatabaseError) as error:
        print(str(error), file=sys.stderr)
        result = 1
    except Exception:
        # Administrative failures must not echo DB driver details or secrets.
        print("DATABASE_COMMAND_FAILED", file=sys.stderr)
        result = 1
    finally:
        if database is not None:
            try:
                database.close()
            except DatabaseError as error:
                print(str(error), file=sys.stderr)
                result = 1
    return result


if __name__ == "__main__":
    raise SystemExit(main())
