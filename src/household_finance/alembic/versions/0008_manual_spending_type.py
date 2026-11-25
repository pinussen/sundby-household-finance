"""Allow manual event classification independently of provider data."""
from alembic import op
import sqlalchemy as sa

revision = "0008_manual_spending_type"
down_revision = "0007_spending_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("spending_transactions", sa.Column("manual_event_type", sa.String(20), nullable=True))


def downgrade():
    with op.batch_alter_table("spending_transactions") as batch:
        batch.drop_column("manual_event_type")
