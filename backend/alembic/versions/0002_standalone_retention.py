"""Add retention_policy column to projects."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_standalone_retention"
down_revision = "0001_initial_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("retention_policy", sa.String(length=32), nullable=False, server_default="keep_final_and_bams"),
    )


def downgrade() -> None:
    op.drop_column("projects", "retention_policy")
