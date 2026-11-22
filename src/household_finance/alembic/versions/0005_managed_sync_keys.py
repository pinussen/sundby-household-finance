"""Recoverable, named combined upload keys with immutable draft scopes."""

from alembic import op
import sqlalchemy as sa


revision = "0005_managed_sync_keys"
down_revision = "0004_automatic_sync"
branch_labels = None
depends_on = None


def _hold_sqlite_drafts():
    """Rebuild a referenced SQLite parent without disabling foreign keys.

    All copies stay inside the same private database transaction. Dropping the
    child first avoids SQLite's RESTRICT action during Alembic's parent copy.
    """
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        return None
    drafts = sa.Table("sync_drafts", sa.MetaData(), autoload_with=connection)
    hold = sa.Table("_managed_keys_drafts", sa.MetaData(), *[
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
        batch.drop_constraint(op.f("ck_upload_capabilities_view_type"), type_="check")
        batch.create_check_constraint(op.f("ck_upload_capabilities_view_type"), "view_type IN ('invoices', 'payments', 'both')")
        batch.add_column(sa.Column("invoice_source_account_alias", sa.String(160), nullable=True))
        batch.add_column(sa.Column("name", sa.String(80), nullable=True))
        batch.add_column(sa.Column("recovery_nonce", sa.String(64), nullable=True))
        batch.add_column(sa.Column("recovery_version", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("replaced_by_id", sa.String(36), nullable=True))
    _restore_sqlite_drafts(held)
    op.add_column("sync_state", sa.Column("recovery_key_check", sa.String(64), nullable=True))
    op.add_column("sync_drafts", sa.Column("resolved_view_type", sa.String(32), nullable=True))
    op.add_column("sync_drafts", sa.Column("resolved_source_account_alias", sa.String(160), nullable=True))
    op.execute(sa.text("""
        UPDATE sync_drafts SET
        resolved_view_type = (SELECT view_type FROM upload_capabilities WHERE id = sync_drafts.capability_id),
        resolved_source_account_alias = (SELECT source_account_alias FROM upload_capabilities WHERE id = sync_drafts.capability_id)
    """))
    op.execute(sa.text("""
        UPDATE upload_capabilities SET last_used_at =
        (SELECT MAX(received_at) FROM sync_drafts WHERE capability_id = upload_capabilities.id)
    """))


def downgrade():
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT COUNT(*) FROM upload_capabilities WHERE view_type = 'both'")):
        raise RuntimeError("MANAGED_SYNC_KEYS_DOWNGRADE_UNSUPPORTED")
    with op.batch_alter_table("sync_drafts") as batch:
        batch.drop_column("resolved_source_account_alias")
        batch.drop_column("resolved_view_type")
    op.drop_column("sync_state", "recovery_key_check")
    held = _hold_sqlite_drafts()
    with op.batch_alter_table("upload_capabilities") as batch:
        batch.drop_constraint(op.f("ck_upload_capabilities_view_type"), type_="check")
        batch.create_check_constraint(op.f("ck_upload_capabilities_view_type"), "view_type IN ('invoices', 'payments')")
        for name in ("replaced_by_id", "last_used_at", "recovery_version", "recovery_nonce", "name", "invoice_source_account_alias"):
            batch.drop_column(name)
    _restore_sqlite_drafts(held)
