"""Purchase orders and idempotent goods receipts; existing inventory is preserved."""
from alembic import op
import sqlalchemy as sa

revision = "b1d12eabc905"
down_revision = "a0d12eabc904"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("purchase_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recommendation_id", sa.Integer(), sa.ForeignKey("inventory_recommendations.id"), nullable=False, unique=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("received_quantity", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("supplier_name", sa.String(200)),
        sa.Column("expected_on", sa.Date()), sa.Column("ordered_on", sa.Date()),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("ordered_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("cancelled_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("cancellation_reason", sa.String(2000)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0 AND received_quantity >= 0 AND received_quantity <= quantity", name="ck_po_quantities"),
        sa.CheckConstraint("status IN ('draft', 'ordered', 'partially_received', 'received', 'cancelled')", name="ck_po_status"))
    op.create_index("ix_purchase_orders_product_id", "purchase_orders", ["product_id"])
    op.create_table("goods_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("purchase_order_id", sa.Integer(), sa.ForeignKey("purchase_orders.id"), nullable=False),
        sa.Column("request_key", sa.String(100), nullable=False, unique=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("reference", sa.String(200), nullable=False),
        sa.Column("received_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_receipt_quantity"),
        sa.UniqueConstraint("purchase_order_id", "reference", name="uq_receipt_delivery_reference"))
    op.create_index("ix_goods_receipts_purchase_order_id", "goods_receipts", ["purchase_order_id"])


def downgrade():
    op.drop_table("goods_receipts")
    op.drop_table("purchase_orders")
