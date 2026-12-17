"""Trace and Span models - compatible with both PostgreSQL and SQLite."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.models import Base


class Trace(Base):
    """Represents a complete trace (collection of spans)."""

    __tablename__ = "traces"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(255), nullable=False)
    # Integration session identifiers are stable opaque strings, not
    # necessarily UUIDs. Keep trace/span IDs UUID-sized without discarding
    # source-system correlation identifiers.
    session_id = Column(String(255), nullable=True, index=True)
    turn_id = Column(String(128), nullable=True, index=True)
    project_id = Column(String(128), nullable=True, index=True)
    environment = Column(String(64), nullable=True)
    service_instance_id = Column(String(128), nullable=True)
    actor_id_hash = Column(String(128), nullable=True)
    schema_version = Column(String(64), nullable=False, default="observer.trace.v1")
    start_time = Column(DateTime(timezone=True), nullable=False)
    end_time = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(20), nullable=False, default="unset")
    meta = Column("metadata", JSON, nullable=True, key="meta")
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Relationships
    spans = relationship("Span", back_populates="trace", cascade="all, delete-orphan")
    correlations = relationship(
        "TraceCorrelation", back_populates="trace", cascade="all, delete-orphan"
    )


class Span(Base):
    """Represents a single span within a trace."""

    __tablename__ = "spans"
    # Governance views list spans of one type over a time window (migration 20261102_span_type).
    __table_args__ = (Index("ix_spans_span_type_start_time", "span_type", "start_time"),)

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    trace_id = Column(
        String(36), ForeignKey("traces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # A reference, not a foreign key: a child span is exported before its parent finishes, and an
    # OpenTelemetry parent may belong to another service (migration 20261019_parent_ref).
    parent_span_id = Column(String(36), nullable=True, index=True)
    name = Column(String(255), nullable=False)
    span_type = Column(String(50), nullable=False, default="generic")
    start_time = Column(DateTime(timezone=True), nullable=False)
    end_time = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(20), nullable=False, default="unset")
    inp = Column("input", JSON, nullable=True, key="inp")
    out = Column("output", JSON, nullable=True, key="out")
    tokens_input = Column(Integer, nullable=True)
    tokens_output = Column(Integer, nullable=True)
    cost_usd = Column(Numeric(10, 6), nullable=True)
    meta = Column("metadata", JSON, nullable=True, key="meta")
    attributes = Column(JSON, nullable=True)

    # Relationships
    trace = relationship("Trace", back_populates="spans")


class TraceCorrelation(Base):
    """One correlation id or version a trace carries (roadmap step 16).

    Keys form a closed set (``app.correlation.KEYS``): ``job_id``, ``run_id`` and
    ``conversation_id`` find a trace from the id another system logged; ``vcs.commit``,
    ``vcs.branch`` and ``service.version`` say which version of the agent produced it, and
    ``observer.build`` which build of the Observer stored it. Read from what was stored (after the
    capture mode), never from fields the capture mode dropped.
    """

    __tablename__ = "trace_correlations"
    __table_args__ = (
        UniqueConstraint("trace_id", "key", "value", name="uq_trace_correlation"),
        Index("ix_trace_correlations_value", "value"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    trace_id = Column(
        String(36), ForeignKey("traces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key = Column(String(32), nullable=False)
    value = Column(String(255), nullable=False)

    trace = relationship("Trace", back_populates="correlations")
