"""Migrations must receive a connection from the application's configuration."""

from alembic import context

from household_finance.models import Base
from household_finance import import_models  # noqa: F401: register versioned import tables
from household_finance import sync_models  # noqa: F401: register private sync tables
from household_finance import savings  # noqa: F401: register savings proposals
from household_finance import budget  # noqa: F401: register monthly budget targets
from household_finance import spending  # noqa: F401: register spending tables


config = context.config
connection = config.attributes.get("connection")
if connection is None or context.is_offline_mode():
    raise RuntimeError("MIGRATION_CONNECTION_REQUIRED")

context.configure(
    connection=connection,
    target_metadata=Base.metadata,
    render_as_batch=connection.dialect.name == "sqlite",
    compare_type=True,
)

with context.begin_transaction():
    context.run_migrations()
