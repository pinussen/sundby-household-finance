"""Store household-reviewed cost comparisons and their decisions."""
from alembic import op
import sqlalchemy as sa

revision = "0015_savings_proposals"
down_revision = "0014_budget_targets"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("savings_proposals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("source", sa.String(200), nullable=False),
        sa.Column("current_minor", sa.BigInteger(), nullable=False),
        sa.Column("offered_minor", sa.BigInteger(), nullable=False),
        sa.Column("fee_minor", sa.BigInteger(), nullable=False),
        sa.Column("delay_months", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False))


def downgrade():
    op.drop_table("savings_proposals")
