"""Source-bound Nordea and Kivra upload capabilities; SEB scopes stay unchanged."""

from alembic import op
import sqlalchemy as sa


revision = "0006_provider_sources"
down_revision = "0005_managed_sync_keys"
branch_labels = None
depends_on = None


def _hold_sqlite_drafts():
    """Preserve referenced child rows while rebuilding the SQLite parent."""
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        return None
    drafts = sa.Table("sync_drafts", sa.MetaData(), autoload_with=connection)
    hold = sa.Table("_provider_sources_drafts", sa.MetaData(), *[
        sa.Column(column.name, column.type, nullable=True) for column in drafts.columns
    ])
    hold.create(connection)
    connection.execute(hold.insert().from_select(list(drafts.c.keys()), sa.select(drafts)))
    drafts.drop(connection)
    return drafts, hold


def _restore_sqlite_drafts(held):
    if held is None:
        return
    connection = op.get_bind()
    drafts, hold = held
    drafts.create(connection)
    connection.execute(drafts.insert().from_select(list(drafts.c.keys()), sa.select(hold)))
    hold.drop(connection)


def upgrade():
    held = _hold_sqlite_drafts()
    with op.batch_alter_table("upload_capabilities") as batch:
        batch.drop_constraint(op.f("ck_upload_capabilities_source"), type_="check")
        batch.create_check_constraint(op.f("ck_upload_capabilities_source"), "source IN ('seb', 'nordea', 'kivra')")
        batch.create_check_constraint(op.f("ck_upload_capabilities_source_view"), "source <> 'kivra' OR view_type = 'invoices'")
    _restore_sqlite_drafts(held)
    op.add_column("sync_matches", sa.Column("observation_source", sa.String(64), nullable=True))


def downgrade():
    connection = op.get_bind()
    if (connection.scalar(sa.text("SELECT COUNT(*) FROM upload_capabilities WHERE source <> 'seb'"))
            or connection.scalar(sa.text("SELECT COUNT(*) FROM sync_matches WHERE observation_source IN ('nordea', 'kivra')"))):
        raise RuntimeError("PROVIDER_SOURCES_DOWNGRADE_UNSUPPORTED")
    op.drop_column("sync_matches", "observation_source")
    held = _hold_sqlite_drafts()
    with op.batch_alter_table("upload_capabilities") as batch:
        batch.drop_constraint(op.f("ck_upload_capabilities_source_view"), type_="check")
        batch.drop_constraint(op.f("ck_upload_capabilities_source"), type_="check")
        batch.create_check_constraint(op.f("ck_upload_capabilities_source"), "source = 'seb'")
    _restore_sqlite_drafts(held)
