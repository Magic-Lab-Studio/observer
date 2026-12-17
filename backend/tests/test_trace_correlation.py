"""Roadmap step 16: correlation ids as first-class search, and every trace tagged with the version
that produced it. Each test fails without ``app/correlation.py`` and its wiring."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import build_info
from app.models.datasets import Dataset
from app.models.runs import DatasetRun, RunResult
from app.models.trace import Trace, TraceCorrelation
from app.ops import migrate
from app.retention import purge_older_than

T0 = 1_760_000_000.0
FULL = "4f2c9a81d0b3e5f67a8c9d0e1f2a3b4c5d6e7f80"


def _span(trace_id: str, **attributes) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "trace_id": trace_id,
        "name": "agent.step",
        "span_type": "generic",
        "start_time": T0,
        "end_time": T0 + 1,
        "status": "ok",
        "attributes": attributes or None,
    }


def _envelope(*, key: str, session_id: str = "sess-1", meta: dict | None = None, **attrs) -> dict:
    return {
        "schema_version": "manitos.telemetry.v1",
        "idempotency_key": key,
        "project_id": "manitos",
        "environment": "test",
        "service_instance_id": "desktop-test-01",
        "session_id": session_id,
        "turn_id": f"turn-{key}",
        "actor_id_hash": "hmac-sha256:anonymous-test",
        "trace": {
            "id": str(uuid.uuid4()),
            "name": "manitos.turn",
            "start_time": T0,
            "end_time": T0 + 2,
            "status": "ok",
            "metadata": meta,
        },
        "spans": [
            {
                "id": str(uuid.uuid4()),
                "name": "llm.generate",
                "span_type": "llm",
                "start_time": T0,
                "end_time": T0 + 1,
                "status": "ok",
                "attributes": attrs or None,
            }
        ],
    }


async def _find(client, **params) -> list[str]:
    response = await client.get("/v1/traces/", params=params)
    assert response.status_code == 200, response.text
    return [t["id"] for t in response.json()["traces"]]


@pytest.fixture
def build(monkeypatch):
    monkeypatch.setattr(build_info, "BUILD_COMMIT", "9e8d7c6")
    return "9e8d7c6"


@pytest.mark.anyio
async def test_a_job_id_from_span_attributes_finds_its_trace_and_no_other(client, build):
    mine, other = str(uuid.uuid4()), str(uuid.uuid4())
    sent = await client.post(
        "/v1/traces/batch",
        json={"spans": [_span(mine, **{"job.id": "job-42"}), _span(other, job_id="job-7")]},
    )
    assert sent.status_code == 200, sent.text

    assert await _find(client, correlation_id="job-42") == [mine]
    trace = (await client.get(f"/v1/traces/{mine}")).json()
    assert trace["correlation"] == {"job_id": ["job-42"]}
    assert trace["version"] == {"observer.build": [build]}


@pytest.mark.anyio
async def test_the_envelope_path_records_run_and_version_and_a_short_hash_finds_it(client, build):
    payload = _envelope(
        key="a",
        meta={"vcs.commit": FULL.upper()},
        run_id="nightly-3",
        **{"vcs.ref.head.name": "main", "service.version": "1.4.0"},
    )
    assert (await client.post("/v1/ingest/manitos/traces", json=payload)).status_code == 200
    other = _envelope(key="b", session_id="sess-2")
    assert (await client.post("/v1/ingest/manitos/traces", json=other)).status_code == 200
    trace_id = payload["trace"]["id"]

    assert await _find(client, correlation_id="nightly-3") == [trace_id]
    assert await _find(client, version=FULL[:7]) == [trace_id]
    assert await _find(client, version=FULL) == [trace_id]
    assert await _find(client, version="1.4.0") == [trace_id]
    assert await _find(client, version="0000000") == []
    listed = (await client.get("/v1/traces/", params={"correlation_id": "nightly-3"})).json()
    assert listed["traces"][0]["version"] == {
        "observer.build": [build],
        "service.version": ["1.4.0"],
        "vcs.branch": ["main"],
        "vcs.commit": [FULL],
    }
    # the build of this Observer is a version of every trace it stored, both of them here
    assert sorted(await _find(client, version=build)) == sorted([trace_id, other["trace"]["id"]])


@pytest.mark.anyio
async def test_a_full_hash_finds_a_trace_tagged_with_the_short_one(client, monkeypatch):
    monkeypatch.setattr(build_info, "BUILD_COMMIT", FULL[:7])
    trace_id = str(uuid.uuid4())
    assert (await client.post("/v1/traces/batch", json={"spans": [_span(trace_id)]})).status_code
    assert await _find(client, version=FULL) == [trace_id]
    # too short to be a commit: no prefix match
    assert await _find(client, version=FULL[:5]) == []


@pytest.mark.anyio
async def test_trace_id_session_turn_and_dataset_run_are_correlation_ids_too(
    client, db_session, build
):
    payload = _envelope(key="c", session_id="conv-77")
    assert (await client.post("/v1/ingest/manitos/traces", json=payload)).status_code == 200
    trace_id = payload["trace"]["id"]
    dataset = Dataset(name="cases", project_id="manitos")
    db_session.add(dataset)
    await db_session.flush()
    run = DatasetRun(dataset_id=dataset.id, version={"commit": FULL})
    db_session.add(run)
    await db_session.flush()
    db_session.add(
        RunResult(run_id=run.id, item_id="i1", trace_id=trace_id, status="pass", checks={})
    )
    await db_session.commit()

    for value in (trace_id, "conv-77", "turn-c", run.id):
        assert await _find(client, correlation_id=value) == [trace_id], value
    assert await _find(client, correlation_id="nothing-here") == []


@pytest.mark.anyio
async def test_only_what_the_capture_mode_stored_becomes_a_correlation(client, db_session, build):
    await client.put("/v1/privacy/projects/manitos", json={"capture_mode": "redacted"})
    payload = _envelope(key="d", conversation_id="ana@example.com", job_id="job-9")
    assert (await client.post("/v1/ingest/manitos/traces", json=payload)).status_code == 200

    rows = (await db_session.execute(select(TraceCorrelation.key, TraceCorrelation.value))).all()
    values = {value for _, value in rows}
    assert "ana@example.com" not in values
    assert ("job_id", "job-9") in {(k, v) for k, v in rows}
    assert await _find(client, correlation_id="ana@example.com") == []


@pytest.mark.anyio
async def test_a_conflicting_span_names_nothing(client, build):
    trace_id = str(uuid.uuid4())
    first = _span(trace_id, job_id="job-1")
    assert (await client.post("/v1/traces/batch", json={"spans": [first]})).status_code == 200
    # the same finished span sent again with other data is a conflict and is not stored
    changed = dict(first, attributes={"job_id": "job-2"}, status="error")
    assert (await client.post("/v1/traces/batch", json={"spans": [changed]})).status_code == 200

    assert await _find(client, correlation_id="job-1") == [trace_id]
    assert await _find(client, correlation_id="job-2") == []


@pytest.mark.anyio
async def test_values_that_are_not_ids_are_ignored_and_a_resend_adds_no_rows(
    client, db_session, build
):
    trace_id = str(uuid.uuid4())
    spans = [_span(trace_id, job_id=True, run_id={"nested": 1}, conversation_id="x" * 300)]
    spans.append(_span(trace_id, job_id=" job-5 "))
    for _ in range(2):
        assert (await client.post("/v1/traces/batch", json={"spans": spans})).status_code == 200

    rows = (await db_session.execute(select(TraceCorrelation.key, TraceCorrelation.value))).all()
    assert sorted(rows) == [("job_id", "job-5"), ("observer.build", build)]


@pytest.mark.anyio
async def test_deleting_a_trace_or_purging_it_removes_its_correlations(client, db_session, build):
    kept, deleted, old = (str(uuid.uuid4()) for _ in range(3))
    spans = [_span(kept, job_id="k"), _span(deleted, job_id="d"), _span(old, job_id="o")]
    assert (await client.post("/v1/traces/batch", json={"spans": spans})).status_code == 200
    assert (await client.delete(f"/v1/traces/{deleted}")).status_code == 200
    trace = await db_session.get(Trace, old)
    trace.created_at = datetime.now(timezone.utc) - timedelta(days=40)
    await db_session.commit()
    await purge_older_than(db_session, 30)

    rows = (await db_session.execute(select(TraceCorrelation.trace_id))).scalars().all()
    assert set(rows) == {kept}


def test_the_migration_creates_the_table(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db = tmp_path / "observatory.db"
    assert migrate.main(["--database-url", f"sqlite+aiosqlite:///{db}"]) == 0
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute("pragma table_info(trace_correlations)")}
        indexes = {row[1] for row in conn.execute("pragma index_list(trace_correlations)")}
    assert {"id", "trace_id", "key", "value"} <= columns
    assert {"ix_trace_correlations_value", "ix_trace_correlations_trace_id"} <= indexes


@pytest.mark.anyio
async def test_enforcing_a_stricter_mode_removes_a_sensitive_correlation(client, db_session, build):
    # PR #127 review (P1): ingested in full, the email was a second plaintext copy in
    # trace_correlations, and enforce rewrote spans and metadata but not those rows.
    await client.put("/v1/privacy/projects/manitos", json={"capture_mode": "full"})
    payload = _envelope(key="e", conversation_id="ana@example.com", job_id="job-11")
    assert (await client.post("/v1/ingest/manitos/traces", json=payload)).status_code == 200
    trace_id = payload["trace"]["id"]
    assert await _find(client, correlation_id="ana@example.com") == [trace_id]

    await client.put("/v1/privacy/projects/manitos", json={"capture_mode": "redacted"})
    done = await client.post("/v1/privacy/projects/manitos/enforce", json={"confirm": True})
    assert done.status_code == 200, done.text
    assert done.json()["correlations_changed"] == 1

    assert await _find(client, correlation_id="ana@example.com") == []
    trace = (await client.get(f"/v1/traces/{trace_id}")).json()
    assert "ana@example.com" not in str(trace)
    assert trace["correlation"] == {"job_id": ["job-11"]}
    assert trace["version"] == {"observer.build": [build]}
    db_session.expire_all()
    values = (await db_session.execute(select(TraceCorrelation.value))).scalars().all()
    assert not any("ana@example.com" in v or "REDACTED" in v for v in values)


@pytest.mark.anyio
async def test_a_value_the_capture_mode_masked_is_not_an_id(client, db_session, build):
    await client.put("/v1/privacy/projects/manitos", json={"capture_mode": "redacted"})
    payload = _envelope(key="f", conversation_id="ana@example.com", run_id="run de ana@example.com")
    assert (await client.post("/v1/ingest/manitos/traces", json=payload)).status_code == 200

    rows = (await db_session.execute(select(TraceCorrelation.key))).scalars().all()
    assert rows == ["observer.build"]
