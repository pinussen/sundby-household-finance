"""Remember private browser observations and report automatic import outcomes."""

from alembic import op
import sqlalchemy as sa


revision = "0004_automatic_sync"
down_revision = "0003_extension_sync"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sync_drafts", sa.Column("summary", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("sync_drafts", sa.Column("review_reasons", sa.JSON(none_as_null=True), nullable=True))
    op.create_table(
        "sync_matches",
        sa.Column("scope_hash", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("occurrence", sa.Integer(), nullable=False),
        sa.Column("record_id", sa.String(64), nullable=False),
        sa.Column("identity", sa.JSON(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("occurrence >= 1", name=op.f("ck_sync_matches_occurrence")),
        sa.ForeignKeyConstraint(["record_id"], ["current_records.record_id"], ondelete="RESTRICT", name="fk_sync_matches_record_id_current_records"),
        sa.PrimaryKeyConstraint("scope_hash", "fingerprint", "occurrence", name="pk_sync_matches"),
    )
    op.create_index("ix_sync_matches_record_id", "sync_matches", ["record_id"])


def downgrade():
    op.drop_index("ix_sync_matches_record_id", table_name="sync_matches")
    op.drop_table("sync_matches")
    op.drop_column("sync_drafts", "review_reasons")
    op.drop_column("sync_drafts", "summary")
