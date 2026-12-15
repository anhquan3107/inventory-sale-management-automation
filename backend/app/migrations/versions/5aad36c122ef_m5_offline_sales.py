"""Classify M5 daily sales as assumed in-store sales."""
from alembic import op
import sqlalchemy as sa


revision = "5aad36c122ef"
down_revision = "08ce301b9fc2"
branch_labels = None
depends_on = None

orders = sa.table("sales_orders", sa.column("sales_channel", sa.String),
                  sa.column("external_reference", sa.String))


def upgrade():
    op.execute(orders.update().where(orders.c.external_reference.like("M5/%"),
                                     orders.c.sales_channel == "M5").values(sales_channel="OFFLINE"))


def downgrade():
    op.execute(orders.update().where(orders.c.external_reference.like("M5/%"),
                                     orders.c.sales_channel == "OFFLINE").values(sales_channel="M5"))
