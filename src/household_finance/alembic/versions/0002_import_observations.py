"""Reviewed imports, immutable observations and optimistic revision control."""

from alembic import op
import sqlalchemy as sa


revision = "0002_import_observations"
down_revision = "0001_account_balances"
branch_labels = None
depends_on = None


def upgrade():
    table = op.create_table(
        "import_revision",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_import_revision_singleton")),
        sa.PrimaryKeyConstraint("id", name="pk_import_revision"),
    )
    op.bulk_insert(table, [{"id": 1, "revision": 0}])
    op.create_table(
        "import_previews",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT", name="fk_import_previews_account_id_accounts"),
        sa.PrimaryKeyConstraint("id", name="pk_import_previews"),
    )
    op.create_table(
        "import_receipts",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("batch_id", sa.String(128), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT", name="fk_import_receipts_account_id_accounts"),
        sa.PrimaryKeyConstraint("id", name="pk_import_receipts"),
        sa.UniqueConstraint("source", "batch_id", name="uq_import_receipts_source_batch"),
    )
    op.create_table(
        "current_records",
        sa.Column("record_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("record_type", sa.String(32), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("conflicted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT", name="fk_current_records_account_id_accounts"),
        sa.PrimaryKeyConstraint("record_id", name="pk_current_records"),
    )
    op.create_index("ix_current_records_account_id", "current_records", ["account_id"])
    op.create_table(
        "record_observations",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("record_id", sa.String(64), nullable=False),
        sa.Column("receipt_id", sa.String(36), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["record_id"], ["current_records.record_id"], ondelete="RESTRICT", name="fk_record_observations_record_id_current_records"),
        sa.ForeignKeyConstraint(["receipt_id"], ["import_receipts.id"], ondelete="RESTRICT", name="fk_record_observations_receipt_id_import_receipts"),
        sa.PrimaryKeyConstraint("id", name="pk_record_observations"),
    )
    op.create_index("ix_record_observations_record_id", "record_observations", ["record_id"])
    op.create_table(
        "collection_observations",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("receipt_id", sa.String(36), nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("scope_key", sa.String(64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["receipt_id"], ["import_receipts.id"], ondelete="RESTRICT", name="fk_collection_observations_receipt_id_import_receipts"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT", name="fk_collection_observations_account_id_accounts"),
        sa.PrimaryKeyConstraint("id", name="pk_collection_observations"),
    )
    op.create_index("ix_collection_observations_account_id", "collection_observations", ["account_id"])
    op.create_index("ix_collection_observations_scope_key", "collection_observations", ["scope_key"])


def downgrade():
    op.drop_index("ix_collection_observations_scope_key", table_name="collection_observations")
    op.drop_index("ix_collection_observations_account_id", table_name="collection_observations")
    op.drop_table("collection_observations")
    op.drop_index("ix_record_observations_record_id", table_name="record_observations")
    op.drop_table("record_observations")
    op.drop_index("ix_current_records_account_id", table_name="current_records")
    op.drop_table("current_records")
    op.drop_table("import_receipts")
    op.drop_table("import_previews")
    op.drop_table("import_revision")
