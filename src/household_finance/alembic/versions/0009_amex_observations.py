"""Retain separate Amex PDF/CSV observations for each logical purchase."""
from alembic import op
import sqlalchemy as sa

revision = "0009_amex_observations"
down_revision = "0008_manual_spending_type"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("amex_source_observations",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("account_id",sa.String(36),sa.ForeignKey("financial_accounts.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("transaction_id",sa.String(36),sa.ForeignKey("spending_transactions.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("source_id",sa.String(200),nullable=False),
        sa.Column("transport",sa.String(40),nullable=False),
        sa.Column("transaction_date",sa.Date(),nullable=False),
        sa.Column("processed_date",sa.Date(),nullable=True),
        sa.Column("merchant",sa.String(200),nullable=False),
        sa.Column("amount_minor",sa.BigInteger(),nullable=False),
        sa.Column("event_type",sa.String(20),nullable=False),
        sa.UniqueConstraint("account_id","transport","source_id",name="uq_amex_source"),
        sa.CheckConstraint("transport IN ('amex-csv','amex-pdf')",name="transport"))
    op.create_index("ix_amex_source_observations_account_id","amex_source_observations",["account_id"])
    op.create_index("ix_amex_source_observations_transaction_id","amex_source_observations",["transaction_id"])

def downgrade():
    op.drop_table("amex_source_observations")
