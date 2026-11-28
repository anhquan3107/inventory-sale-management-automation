"""Add historical sales import preview staging."""

from alembic import op
import sqlalchemy as sa


revision = "99d12eabc903"
down_revision = "88d12eabc902"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "import_batches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_system", sa.String(64), nullable=False),
        sa.Column("file_name", sa.String(160)),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("parser_version", sa.Integer(), nullable=False),
        sa.Column("mapping", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("report", sa.JSON(), nullable=False),
        sa.Column("uploaded_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_import_batches_expires_at", "import_batches", ["expires_at"])
    op.create_table(
        "import_rows",
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("import_batches.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("row_number", sa.Integer(), primary_key=True),
        sa.Column("normalized", sa.JSON()),
        sa.Column("issues", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("import_rows")
    op.drop_index("ix_import_batches_expires_at", table_name="import_batches")
    op.drop_table("import_batches")
