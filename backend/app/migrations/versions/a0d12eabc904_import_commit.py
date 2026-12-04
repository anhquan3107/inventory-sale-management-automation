"""Add historical sales invoice identities and batch commit audit."""

from alembic import op
import sqlalchemy as sa


revision = "a0d12eabc904"
down_revision = "99d12eabc903"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("import_batches") as batch:
        batch.add_column(sa.Column("committed_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("committed_by_user_id", sa.Integer()))
        batch.add_column(sa.Column("commit_request_key", sa.String(100)))
        batch.add_column(sa.Column("commit_summary", sa.JSON(none_as_null=True)))
        batch.create_foreign_key("fk_import_batches_committer", "users", ["committed_by_user_id"], ["id"])

    op.create_table(
        "import_invoices",
        sa.Column("source_system", sa.String(64), primary_key=True),
        sa.Column("invoice_no", sa.String(160), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("sales_order_id", sa.Integer(), sa.ForeignKey("sales_orders.id"), nullable=False, unique=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("import_batches.id"), nullable=False),
    )
    op.create_index("ix_import_invoices_batch_id", "import_invoices", ["batch_id"])


def downgrade():
    op.drop_table("import_invoices")
    with op.batch_alter_table("import_batches") as batch:
        batch.drop_constraint("fk_import_batches_committer", type_="foreignkey")
        batch.drop_column("commit_summary")
        batch.drop_column("commit_request_key")
        batch.drop_column("committed_by_user_id")
        batch.drop_column("committed_at")
