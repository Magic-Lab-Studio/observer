"""What a sender could not deliver (roadmap Later: drop counters reported by the sender).

A sender (the Python SDK's exporter, or any emitter speaking the same contract) reports its own
counters since it started with ``POST /v1/ingest/sender-report``: spans it dropped, evicted or
expired from its spool, spans the backend rejected, and spans still waiting. These are spans the
Observer never received, so only the sender can say how many there were. One row per (project,
sender instance): a newer report replaces the older one.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, String, UniqueConstraint

from app.models import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SenderReport(Base):
    __tablename__ = "sender_reports"
    __table_args__ = (
        UniqueConstraint("project_id", "service_instance_id", name="uq_sender_report"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String(128), nullable=False, index=True)
    service_instance_id = Column(String(128), nullable=False, default="")
    started_at = Column(DateTime(timezone=True), nullable=False)  # when the sender's counters began
    reported_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    counters = Column(JSON, nullable=False)
