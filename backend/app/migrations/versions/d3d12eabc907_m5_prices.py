"""Versioned M5 products retain their native weekly selling-price history."""
from alembic import op
import sqlalchemy as sa

revision = "d3d12eabc907"
down_revision = "c2d12eabc906"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("m5_prices",
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), primary_key=True),
        sa.Column("wm_yr_wk", sa.Integer(), primary_key=True),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("week_end", sa.Date(), nullable=False),
        sa.Column("sell_price", sa.Numeric(14, 4), nullable=False),
        sa.CheckConstraint("sell_price > 0", name="ck_m5_price_positive"),
        sa.CheckConstraint("week_end >= week_start", name="ck_m5_price_dates"))


def downgrade():
    op.drop_table("m5_prices")
