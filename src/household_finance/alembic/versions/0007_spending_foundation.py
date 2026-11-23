"""Separate financial account and booked spending transaction foundation."""
from alembic import op
import sqlalchemy as sa

revision = "0007_spending_foundation"
down_revision = "0006_provider_sources"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "financial_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("alias", sa.String(100), nullable=False, unique=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.CheckConstraint("kind IN ('bank', 'card')", name=op.f("ck_financial_accounts_kind")),
    )
    op.create_table(
        "spending_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("merchant_pattern", sa.String(200), nullable=False, unique=True),
        sa.Column("category", sa.String(100), nullable=False),
    )
    op.create_table(
        "spending_transactions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("financial_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_id", sa.String(200), nullable=False),
        sa.Column("transport", sa.String(40), nullable=False),
        sa.Column("booked_on", sa.Date(), nullable=False),
        sa.Column("merchant", sa.String(200), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("event_type", sa.String(20), nullable=False),
        sa.Column("category", sa.String(100)),
        sa.Column("manual_category", sa.String(100)),
        sa.Column("status", sa.String(12), nullable=False, server_default="booked"),
        sa.CheckConstraint("event_type IN ('purchase','refund','fee','interest','transfer','card_payment','unknown')", name=op.f("ck_spending_transactions_event_type")),
        sa.CheckConstraint("status = 'booked'", name=op.f("ck_spending_transactions_booked_only")),
        sa.UniqueConstraint("account_id", "source_id", name=op.f("uq_spending_source")),
    )
    op.create_index("ix_spending_transactions_account_id", "spending_transactions", ["account_id"])
    op.create_index("ix_spending_transactions_booked_on", "spending_transactions", ["booked_on"])


def downgrade():
    op.drop_index("ix_spending_transactions_booked_on", table_name="spending_transactions")
    op.drop_index("ix_spending_transactions_account_id", table_name="spending_transactions")
    op.drop_table("spending_transactions")
    op.drop_table("spending_rules")
    op.drop_table("financial_accounts")
