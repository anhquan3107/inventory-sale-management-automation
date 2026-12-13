"""Separate imported demand observations from transactional sales."""
from alembic import op
import sqlalchemy as sa

revision = "c2d12eabc906"
down_revision = "b1d12eabc905"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("daily_demand",
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity >= 0", name="ck_daily_demand_quantity"))


def downgrade():
    op.drop_table("daily_demand")
