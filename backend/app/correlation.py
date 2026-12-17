"""Correlation ids and versions of a trace, stored for search (roadmap step 16).

A trace often has to be found from an id another system logged: the job a worker ran, the run of a
pipeline, the conversation of a chat, or the trace id itself. And a failure is only useful when it
says which version of the agent produced it. Both used to live only inside span attributes, where
no query could reach them.

At ingestion, the values below are read from what was stored (the trace metadata and every span's
attributes and metadata, after the project's capture mode) and kept as rows of
``trace_correlations``. The key set is closed: a field not listed here is never copied.

* ``job_id`` from ``job_id`` / ``job.id``; ``run_id`` from ``run_id`` / ``run.id``;
  ``conversation_id`` from ``conversation_id`` / ``conversation.id`` / ``gen_ai.conversation.id``.
* ``vcs.commit`` from ``vcs.commit`` (the convention of the cost per merged change) or the
  OpenTelemetry ``vcs.ref.head.revision``; ``vcs.branch`` from ``vcs.branch`` /
  ``vcs.ref.head.name``; ``service.version``.
* ``observer.build``: the short commit of the Observer that stored the trace
  (``build_info.BUILD_COMMIT``), when it is known.

Traces stored before this change carry no rows. They are still found by their own id, their
session and the dataset runs that checked them, which the search reads from their own tables.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import build_info
from app.models.trace import Span, Trace, TraceCorrelation

ALIASES: dict[str, tuple[str, ...]] = {
    "job_id": ("job_id", "job.id"),
    "run_id": ("run_id", "run.id"),
    "conversation_id": ("conversation_id", "conversation.id", "gen_ai.conversation.id"),
    "vcs.commit": ("vcs.commit", "vcs.ref.head.revision"),
    "vcs.branch": ("vcs.branch", "vcs.ref.head.name"),
    "service.version": ("service.version",),
}
CORRELATION_KEYS = ("job_id", "run_id", "conversation_id")
VERSION_KEYS = ("vcs.commit", "vcs.branch", "service.version", "observer.build")
KEYS = (*ALIASES, "observer.build")
MAX_VALUE = 255
# A trace naming hundreds of jobs is not a correlation, it is data: keep the first few per key.
MAX_VALUES_PER_KEY = 20
_LOWERCASE = {"vcs.commit", "observer.build"}
REDACTED_MARK = "[REDACTED:"  # app.capture.redact_text and redact_json


def _clean(key: str, raw: Any) -> str | None:
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        return None
    value = str(raw).strip()
    if not value or len(value) > MAX_VALUE or any(ord(c) < 32 for c in value):
        return None
    if REDACTED_MARK in value:
        # the capture mode masked it (all or part): it is no longer the id another system logged
        return None
    return value.lower() if key in _LOWERCASE else value


_RUNNING = object()


def extract(sources: Iterable[dict | None], build: Any = _RUNNING) -> set[tuple[str, str]]:
    """The (key, value) pairs the given attribute and metadata dicts carry, plus the build of
    this Observer (``build_info.BUILD_COMMIT`` unless another is given)."""
    if build is _RUNNING:
        build = build_info.BUILD_COMMIT
    found: dict[str, list[str]] = {}
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key, names in ALIASES.items():
            for name in names:
                value = _clean(key, source.get(name))
                values = found.setdefault(key, [])
                if value is not None and value not in values and len(values) < MAX_VALUES_PER_KEY:
                    values.append(value)
    pairs = {(key, value) for key, values in found.items() for value in values}
    build_value = _clean("observer.build", build)
    if build_value:
        pairs.add(("observer.build", build_value))
    return pairs


async def record_correlations(
    session: AsyncSession,
    trace: Trace,
    sources: Iterable[dict | None],
    build: Any = _RUNNING,
) -> None:
    """Add the pairs ``sources`` carry to ``trace``; pairs already stored are kept, never
    duplicated. Call after the trace row exists (flushed)."""
    pairs = extract(sources, build)
    if not pairs:
        return
    stored = await session.execute(
        select(TraceCorrelation.key, TraceCorrelation.value).where(
            TraceCorrelation.trace_id == trace.id
        )
    )
    have = {(row.key, row.value) for row in stored}
    counts: dict[str, int] = {}
    for key, _ in have:
        counts[key] = counts.get(key, 0) + 1
    for key, value in sorted(pairs - have):
        if counts.get(key, 0) >= MAX_VALUES_PER_KEY:
            continue
        counts[key] = counts.get(key, 0) + 1
        session.add(TraceCorrelation(trace_id=trace.id, key=key, value=value))
    await session.flush()


async def rebuild_correlations(session: AsyncSession, trace_ids: list[str]) -> int:
    """Re-derive the correlations of ``trace_ids`` from what is stored now, after the capture
    mode was re-applied to it (privacy ``enforce``). A value the new mode redacted or dropped
    stops being a correlation and its row is deleted; a masked value (``[REDACTED:…]``) is never
    one, as at ingestion. ``observer.build`` is kept: it says which build stored the trace, not
    what the trace carried. Returns the number of rows deleted or added."""
    changed = 0
    for trace_id in trace_ids:
        trace = await session.get(Trace, trace_id)
        if trace is None:
            continue
        spans = await session.execute(
            select(Span.attributes, Span.meta).where(Span.trace_id == trace_id)
        )
        sources: list[dict | None] = [trace.meta]
        for row in spans:
            sources += [row.attributes, row.meta]
        want = extract(sources, build=None)
        rows = (
            await session.execute(
                select(TraceCorrelation).where(
                    TraceCorrelation.trace_id == trace_id,
                    TraceCorrelation.key != "observer.build",
                )
            )
        ).scalars()
        have: set[tuple[str, str]] = set()
        for row in rows:
            if (row.key, row.value) in want:
                have.add((row.key, row.value))
            else:
                await session.delete(row)
                changed += 1
        for key, value in sorted(want - have):
            session.add(TraceCorrelation(trace_id=trace_id, key=key, value=value))
            changed += 1
    await session.flush()
    return changed


async def correlations_for(
    session: AsyncSession, trace_ids: list[str]
) -> dict[str, dict[str, list[str]]]:
    """``{trace_id: {key: [values]}}`` for the given traces, values in a stable order."""
    if not trace_ids:
        return {}
    rows = await session.execute(
        select(TraceCorrelation.trace_id, TraceCorrelation.key, TraceCorrelation.value)
        .where(TraceCorrelation.trace_id.in_(trace_ids))
        .order_by(TraceCorrelation.key, TraceCorrelation.value)
    )
    out: dict[str, dict[str, list[str]]] = {}
    for row in rows:
        out.setdefault(str(row.trace_id), {}).setdefault(row.key, []).append(row.value)
    return out


def split(pairs: dict[str, list[str]] | None) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The correlation ids and the version keys of one trace's pairs."""
    pairs = pairs or {}
    correlation = {k: v for k, v in pairs.items() if k in CORRELATION_KEYS}
    version = {k: v for k, v in pairs.items() if k in VERSION_KEYS}
    return correlation, version
