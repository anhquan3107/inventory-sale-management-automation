"""Retire the prototype workspace and legacy forecast-only M5 storage."""
from importlib import import_module

from alembic import context, op
import sqlalchemy as sa


revision = "08ce301b9fc2"
down_revision = "f7d12eabc911"
branch_labels = None
depends_on = None

# Children precede parents. Other tables, including shared forecast evidence, stay in place.
retired = ("sandbox_movements", "sandbox_receipts", "sandbox_orders", "sandbox_recommendations",
           "sandbox_products", "sandboxes", "m5_prices", "daily_demand")


def upgrade():
    db = op.get_bind()
    tables = set(sa.inspect(db).get_table_names())
    for name in retired:
        if name in tables and db.execute(sa.text(f"SELECT 1 FROM {name} LIMIT 1")).first():
            if context.get_x_argument(as_dictionary=True).get("m5_archive_verified") != "yes":
                raise RuntimeError("Convert the M5 records and verify a backup before using -x m5_archive_verified=yes.")
            break
    for name in retired:
        if name in tables:
            op.drop_table(name)


def downgrade():
    # These revisions recreate the preceding schema. Archived rows require the backup.
    for module in ("c2d12eabc906_daily_demand", "d3d12eabc907_m5_prices"):
        import_module(f"migrations.versions.{module}").upgrade()
