"""Archive bill plans without moving or deleting financial history."""
from alembic import op
import sqlalchemy as sa

revision="0011_plan_archives"
down_revision="0010_learned_spending_rules"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("plan_archives",
        sa.Column("account_id",sa.String(36),sa.ForeignKey("accounts.id",ondelete="RESTRICT"),primary_key=True),
        sa.Column("archived_at",sa.DateTime(timezone=True),nullable=False))

def downgrade():
    op.drop_table("plan_archives")
