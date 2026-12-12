"""Licensing: access_keys, activations, analysis_consumptions."""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_licensing"
down_revision = "0002_standalone_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "access_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("label", sa.String(200), nullable=False, server_default=""),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_analyses", sa.Integer(), nullable=True),
        sa.Column("used_analyses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_activations", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_access_keys_key_hash", "access_keys", ["key_hash"])
    op.create_table(
        "activations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key_id", sa.Integer(), sa.ForeignKey("access_keys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("machine_fingerprint", sa.String(128), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_activations_key_id", "activations", ["key_id"])
    op.create_table(
        "analysis_consumptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key_id", sa.Integer(), sa.ForeignKey("access_keys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_ref", sa.String(200), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("key_id", "project_ref", name="uq_consumption_key_project"),
    )
    op.create_index("ix_analysis_consumptions_key_id", "analysis_consumptions", ["key_id"])


def downgrade() -> None:
    op.drop_table("analysis_consumptions")
    op.drop_table("activations")
    op.drop_table("access_keys")
