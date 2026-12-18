"""add sender_reports (what a sender could not deliver, reported by the sender)

Revision ID: 20261218_sender_reports
Revises: 20261217_correlations
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261218_sender_reports"
down_revision: str | None = "20261217_correlations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """One row per (project, sender instance); a new report replaces the previous one."""

    op.create_table(
        "sender_reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("project_id", sa.String(length=128), nullable=False),
        sa.Column("service_instance_id", sa.String(length=128), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("counters", sa.JSON(), nullable=False),
        sa.UniqueConstraint("project_id", "service_instance_id", name="uq_sender_report"),
    )
    op.create_index("ix_sender_reports_project_id", "sender_reports", ["project_id"])


def downgrade() -> None:
    """Drop the table."""

    op.drop_index("ix_sender_reports_project_id", table_name="sender_reports")
    op.drop_table("sender_reports")
