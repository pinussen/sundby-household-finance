"""Independent bank-account balances and successful transaction fetch windows."""
from alembic import op
import sqlalchemy as sa

revision="0013_financial_history"
down_revision="0012_plan_transfers"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("financial_balances",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("account_id",sa.String(36),sa.ForeignKey("financial_accounts.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("observed_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("effective_at",sa.DateTime(timezone=True),nullable=True),
        sa.Column("balance_type",sa.String(16),nullable=False),
        sa.Column("amount_minor",sa.BigInteger(),nullable=False),
        sa.UniqueConstraint("account_id","observed_at","balance_type",name="uq_financial_balance_observation"))
    op.create_index("ix_financial_balances_account_id","financial_balances",["account_id"])
    op.create_table("financial_coverage",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("account_id",sa.String(36),sa.ForeignKey("financial_accounts.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("start_on",sa.Date(),nullable=False),
        sa.Column("end_on",sa.Date(),nullable=False),
        sa.Column("observed_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("accepted",sa.Integer(),nullable=False),
        sa.Column("skipped",sa.Integer(),nullable=False))
    op.create_index("ix_financial_coverage_account_id","financial_coverage",["account_id"])

def downgrade():
    op.drop_table("financial_coverage")
    op.drop_table("financial_balances")
