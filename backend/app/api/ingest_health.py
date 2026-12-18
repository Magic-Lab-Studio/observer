"""Is telemetry still arriving? (``GET /v1/ingest/health``)

Per project: when the last trace was stored and how many arrived in the last 5 minutes, hour and
day. A sender that stops (crashed, blocked, spool full) shows up as growing silence, which the
``ingest_silence_minutes`` alert metric turns into a notification.

A sender can also say what never reached the Observer (``POST /v1/ingest/sender-report``): spans
it dropped, evicted or expired from its spool, spans the backend rejected, and spans still waiting.
The health of a project then carries ``sender``: those counters summed over its instances, each
counted since that instance started. A project that has only reports and no trace is listed too:
it is the sender that never got anything through.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import DbSession
from app.models.sender import SenderReport
from app.models.trace import Trace

# The Python SDK exporter's ``stats()``; a sender reports any subset. Closed: an unknown key is 422.
SENDER_COUNTERS = (
    "exported",
    "retried",
    "rejected",
    "dropped",
    "spooled",
    "recovered",
    "spool_evicted",
    "spool_expired",
    "pending",
)
NOT_DELIVERED = ("dropped", "spool_evicted", "spool_expired")
_MAX_COUNT = 10**12

router = APIRouter()


def _aware(value: datetime | None) -> datetime | None:
    """UTC and timezone-aware. A value with an offset is converted, not relabelled: SQLite keeps
    the wall clock and drops the offset, so an unconverted start would be compared in the wrong
    zone (Codex review of #132)."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def silence_minutes(
    session: AsyncSession, project_id: str, environment: str | None, now: datetime
) -> float | None:
    """Minutes since the project's last stored trace; ``None`` if it never sent one."""
    query = select(func.max(Trace.created_at)).where(Trace.project_id == project_id)
    if environment:
        query = query.where(Trace.environment == environment)
    last = _aware((await session.execute(query)).scalar_one_or_none())
    return None if last is None else max(0.0, (now - last).total_seconds() / 60.0)


class SenderCounters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exported: int = Field(0, ge=0, le=_MAX_COUNT)
    retried: int = Field(0, ge=0, le=_MAX_COUNT)
    rejected: int = Field(0, ge=0, le=_MAX_COUNT)
    dropped: int = Field(0, ge=0, le=_MAX_COUNT)
    spooled: int = Field(0, ge=0, le=_MAX_COUNT)
    recovered: int = Field(0, ge=0, le=_MAX_COUNT)
    spool_evicted: int = Field(0, ge=0, le=_MAX_COUNT)
    spool_expired: int = Field(0, ge=0, le=_MAX_COUNT)
    pending: int = Field(0, ge=0, le=_MAX_COUNT)


class SenderReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=128)
    service_instance_id: str = Field("", max_length=128)
    started_at: datetime
    counters: SenderCounters


def upsert_report(dialect: str, values: dict[str, Any]):
    """Insert the report, or replace the stored one only if it is from the same or a later start."""
    insert = postgresql_insert if dialect == "postgresql" else sqlite_insert
    statement = insert(SenderReport).values(**values)
    return statement.on_conflict_do_update(
        index_elements=["project_id", "service_instance_id"],
        set_={k: statement.excluded[k] for k in ("started_at", "reported_at", "counters")},
        where=SenderReport.started_at <= statement.excluded.started_at,
    )


@router.post("/sender-report")
async def sender_report(body: SenderReportIn, session: AsyncSession = DbSession) -> dict[str, Any]:
    """Store a sender's counters since it started. A report from an earlier start of the same
    instance than the one stored (a late retry from before a restart) changes nothing.

    One conditional upsert, so two reports arriving together cannot both pass the start check
    and let the older one win, and two first reports cannot both insert."""
    values = {
        "id": str(uuid.uuid4()),
        "project_id": body.project_id,
        "service_instance_id": body.service_instance_id,
        "started_at": _aware(body.started_at),
        "reported_at": datetime.now(timezone.utc),
        "counters": body.counters.model_dump(),
    }
    result = await session.execute(upsert_report(session.get_bind().dialect.name, values))
    await session.commit()
    if result.rowcount == 0:
        return {"stored": False, "reason": "an older start than the report on file"}
    return {"stored": True}


async def _senders(session: AsyncSession) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in (await session.execute(select(SenderReport))).scalars():
        c = row.counters or {}
        entry = out.setdefault(
            row.project_id,
            {
                "instances": 0,
                "not_delivered": 0,
                "rejected": 0,
                "pending": 0,
                "last_report_at": None,
            },
        )
        entry["instances"] += 1
        entry["not_delivered"] += sum(int(c.get(k) or 0) for k in NOT_DELIVERED)
        entry["rejected"] += int(c.get("rejected") or 0)
        entry["pending"] += int(c.get("pending") or 0)
        at = _aware(row.reported_at).isoformat()
        entry["last_report_at"] = max(entry["last_report_at"] or at, at)
    return out


@router.get("/health")
async def ingest_health(session: AsyncSession = DbSession) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    t5, t60, t24 = (now - timedelta(minutes=5), now - timedelta(hours=1), now - timedelta(days=1))
    rows = (
        await session.execute(
            select(
                Trace.project_id,
                func.max(Trace.created_at),
                func.count().filter(Trace.created_at >= t5),
                func.count().filter(Trace.created_at >= t60),
                func.count().filter(Trace.created_at >= t24),
            )
            .where(Trace.project_id.is_not(None))
            .group_by(Trace.project_id)
        )
    ).all()
    senders = await _senders(session)
    projects = []
    for project_id, last, n5, n60, n24 in rows:
        last = _aware(last)
        projects.append(
            {
                "project_id": project_id,
                "last_trace_at": last.isoformat() if last else None,
                "silence_minutes": round((now - last).total_seconds() / 60.0, 1) if last else None,
                "traces_5m": n5,
                "traces_1h": n60,
                "traces_24h": n24,
                "sender": senders.pop(project_id, None),
            }
        )
    for project_id, sender in senders.items():  # reports but no trace: nothing got through
        projects.append(
            {
                "project_id": project_id,
                "last_trace_at": None,
                "silence_minutes": None,
                "traces_5m": 0,
                "traces_1h": 0,
                "traces_24h": 0,
                "sender": sender,
            }
        )
    projects.sort(key=lambda p: p["silence_minutes"] if p["silence_minutes"] is not None else 1e9)
    return {"checked_at": now.isoformat(), "projects": projects}
