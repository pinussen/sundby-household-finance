"""Initial account and observed-balance storage shared by both backends."""

from alembic import op
import sqlalchemy as sa


revision = "0001_account_balances"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("alias", sa.String(100), nullable=False),
        sa.Column("bank", sa.String(32), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("currency = 'SEK'", name=op.f("ck_accounts_currency_sek")),
        sa.PrimaryKeyConstraint("id", name="pk_accounts"),
        sa.UniqueConstraint("alias", name="uq_accounts_alias"),
    )
    op.create_table(
        "balance_snapshots",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("balance_type", sa.String(16), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "currency = 'SEK'", name=op.f("ck_balance_snapshots_currency_sek")
        ),
        sa.CheckConstraint(
            "balance_type IN ('booked', 'available', 'unknown')",
            name=op.f("ck_balance_snapshots_balance_type"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], ondelete="RESTRICT",
            name="fk_balance_snapshots_account_id_accounts",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_balance_snapshots"),
    )
    op.create_index(
        "ix_balance_snapshots_account_id", "balance_snapshots", ["account_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_balance_snapshots_account_id", table_name="balance_snapshots")
    op.drop_table("balance_snapshots")
    op.drop_table("accounts")
