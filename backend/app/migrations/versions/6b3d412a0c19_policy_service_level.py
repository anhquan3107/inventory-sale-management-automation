"""Allow weekly replenishment policies to target a cycle service level."""
from alembic import op
import sqlalchemy as sa

revision = "6b3d412a0c19"
down_revision = "5aad36c122ef"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("replenishment_policies") as batch:
        batch.add_column(sa.Column("service_level", sa.Integer(), nullable=True))
        batch.create_check_constraint("ck_policy_service_level", "service_level IN (90, 95, 99)")


def downgrade():
    with op.batch_alter_table("replenishment_policies") as batch:
        batch.drop_constraint("ck_policy_service_level", type_="check")
        batch.drop_column("service_level")
