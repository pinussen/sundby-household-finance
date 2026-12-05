"""Opt-in exact merchant rules for historical and future transactions."""
from alembic import op
import sqlalchemy as sa

revision="0010_learned_spending_rules"
down_revision="0009_amex_observations"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("learned_spending_rules",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("account_id",sa.String(36),sa.ForeignKey("financial_accounts.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("merchant_key",sa.String(64),nullable=False),
        sa.Column("direction",sa.String(3),nullable=False),
        sa.Column("event_type",sa.String(20),nullable=True),
        sa.Column("category",sa.String(100),nullable=True),
        sa.UniqueConstraint("account_id","merchant_key","direction",name="uq_learned_spending_rule"),
        sa.CheckConstraint("direction IN ('in','out')",name="direction"))
    op.create_index("ix_learned_spending_rules_account_id","learned_spending_rules",["account_id"])

def downgrade():
    op.drop_table("learned_spending_rules")
