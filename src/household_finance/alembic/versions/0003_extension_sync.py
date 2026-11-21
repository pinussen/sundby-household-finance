"""Revocable upload-only capabilities and durable reviewed extension drafts."""

from alembic import op
import sqlalchemy as sa


revision = "0003_extension_sync"
down_revision = "0002_import_observations"
branch_labels = None
depends_on = None


def upgrade():
    table = op.create_table(
        "sync_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_sync_state_singleton")),
        sa.PrimaryKeyConstraint("id", name="pk_sync_state"),
    )
    op.bulk_insert(table, [{"id": 1, "revision": 0}])
    op.create_table(
        "upload_capabilities",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("source_user_alias", sa.String(160), nullable=False),
        sa.Column("source_account_alias", sa.String(160), nullable=True),
        sa.Column("view_type", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_uploads", sa.Integer(), nullable=False),
        sa.CheckConstraint("source = 'seb'", name=op.f("ck_upload_capabilities_source")),
        sa.CheckConstraint("view_type IN ('invoices', 'payments')", name=op.f("ck_upload_capabilities_view_type")),
        sa.CheckConstraint("view_type = 'invoices' OR source_account_alias IS NOT NULL", name=op.f("ck_upload_capabilities_payment_scope")),
        sa.CheckConstraint("window_uploads >= 0", name=op.f("ck_upload_capabilities_window_uploads")),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT", name="fk_upload_capabilities_account_id_accounts"),
        sa.PrimaryKeyConstraint("id", name="pk_upload_capabilities"),
        sa.UniqueConstraint("token_hash", name="uq_upload_capabilities_token_hash"),
    )
    op.create_index("ix_upload_capabilities_actor", "upload_capabilities", ["actor"])
    op.create_table(
        "sync_drafts",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("capability_id", sa.String(36), nullable=False),
        sa.Column("upload_id", sa.String(36), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("observation", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("rows_observed", sa.Integer(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("preview_id", sa.String(36), nullable=True),
        sa.Column("receipt_id", sa.String(36), nullable=True),
        sa.CheckConstraint("status IN ('needs_review', 'committed', 'discarded', 'expired')", name=op.f("ck_sync_drafts_status")),
        sa.CheckConstraint("rows_observed >= 1 AND rows_observed <= 200", name=op.f("ck_sync_drafts_rows_observed")),
        sa.ForeignKeyConstraint(["capability_id"], ["upload_capabilities.id"], ondelete="RESTRICT", name="fk_sync_drafts_capability_id_upload_capabilities"),
        sa.ForeignKeyConstraint(["preview_id"], ["import_previews.id"], ondelete="SET NULL", name="fk_sync_drafts_preview_id_import_previews"),
        sa.ForeignKeyConstraint(["receipt_id"], ["import_receipts.id"], ondelete="RESTRICT", name="fk_sync_drafts_receipt_id_import_receipts"),
        sa.PrimaryKeyConstraint("id", name="pk_sync_drafts"),
        sa.UniqueConstraint("capability_id", "upload_id", name="uq_sync_drafts_capability_upload"),
    )
    op.create_index("ix_sync_drafts_capability_id", "sync_drafts", ["capability_id"])
    op.create_index("ix_sync_drafts_expires_at", "sync_drafts", ["expires_at"])


def downgrade():
    op.drop_index("ix_sync_drafts_expires_at", table_name="sync_drafts")
    op.drop_index("ix_sync_drafts_capability_id", table_name="sync_drafts")
    op.drop_table("sync_drafts")
    op.drop_index("ix_upload_capabilities_actor", table_name="upload_capabilities")
    op.drop_table("upload_capabilities")
    op.drop_table("sync_state")
