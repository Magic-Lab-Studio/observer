"""add trace_correlations (correlation ids and versions of a trace, for search)

Revision ID: 20261217_correlations
Revises: 20261126_vcs_events
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261217_correlations"
down_revision: str | None = "20261126_vcs_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """One row per (trace, key, value); deleting a trace deletes its rows. Existing traces get
    none: they are found by their id, session and dataset runs, which have their own tables."""

    op.create_table(
        "trace_correlations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "trace_id",
            sa.String(length=36),
            sa.ForeignKey("traces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("value", sa.String(length=255), nullable=False),
        sa.UniqueConstraint("trace_id", "key", "value", name="uq_trace_correlation"),
    )
    op.create_index("ix_trace_correlations_trace_id", "trace_correlations", ["trace_id"])
    op.create_index("ix_trace_correlations_value", "trace_correlations", ["value"])


def downgrade() -> None:
    """Drop the table."""

    op.drop_index("ix_trace_correlations_value", table_name="trace_correlations")
    op.drop_index("ix_trace_correlations_trace_id", table_name="trace_correlations")
    op.drop_table("trace_correlations")
