"""Monthly household spending targets, effective until superseded."""
from alembic import op
import sqlalchemy as sa

revision = "0014_budget_targets"
down_revision = "0013_financial_history"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "budget_targets",
        sa.Column("category", sa.String(100), primary_key=True),
        sa.Column("effective_month", sa.Date(), primary_key=True),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
    )


def downgrade():
    op.drop_table("budget_targets")
