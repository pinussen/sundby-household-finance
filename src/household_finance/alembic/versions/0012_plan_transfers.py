"""Reviewed relocations of source data between existing plans."""
from alembic import op
import sqlalchemy as sa

revision="0012_plan_transfers"
down_revision="0011_plan_archives"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("plan_transfers",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("source_plan_id",sa.String(36),sa.ForeignKey("accounts.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("target_plan_id",sa.String(36),sa.ForeignKey("accounts.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("source",sa.String(64),nullable=False),
        sa.Column("actor",sa.String(100),nullable=False),
        sa.Column("revision",sa.BigInteger(),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("detail",sa.JSON(),nullable=False))
    op.create_index("ix_plan_transfers_source_plan_id","plan_transfers",["source_plan_id"])
    op.create_index("ix_plan_transfers_target_plan_id","plan_transfers",["target_plan_id"])

def downgrade():
    op.drop_table("plan_transfers")
