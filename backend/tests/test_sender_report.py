"""A sender reports what never reached the Observer; the ingest health shows it per project."""

from datetime import datetime, timedelta, timezone

import pytest

START = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def _report(project="snd", instance="w1", started=START, **counters):
    return {
        "project_id": project,
        "service_instance_id": instance,
        "started_at": started.isoformat(),
        "counters": counters,
    }


async def _health(client, project):
    projects = (await client.get("/v1/ingest/health")).json()["projects"]
    return next(p for p in projects if p["project_id"] == project)


@pytest.mark.anyio
async def test_a_sender_that_never_got_through_is_listed_with_what_it_lost(client):
    sent = await client.post(
        "/v1/ingest/sender-report",
        json=_report(dropped=3, spool_evicted=2, spool_expired=1, rejected=4, pending=7),
    )
    assert sent.status_code == 200 and sent.json() == {"stored": True}
    health = await _health(client, "snd")
    assert health["last_trace_at"] is None and health["traces_24h"] == 0
    sender = health["sender"]
    assert (
        sender["instances"],
        sender["not_delivered"],
        sender["rejected"],
        sender["pending"],
    ) == (
        1,
        6,
        4,
        7,
    )


@pytest.mark.anyio
async def test_instances_add_up_and_a_newer_report_replaces_the_older(client):
    await client.post("/v1/ingest/sender-report", json=_report(instance="a", dropped=1))
    await client.post("/v1/ingest/sender-report", json=_report(instance="b", dropped=10))
    await client.post("/v1/ingest/sender-report", json=_report(instance="a", dropped=5))
    assert (await _health(client, "snd"))["sender"]["not_delivered"] == 15

    # A late report from before instance b restarted must not undo its newer one.
    restarted = START + timedelta(hours=1)
    await client.post(
        "/v1/ingest/sender-report", json=_report(instance="b", started=restarted, dropped=2)
    )
    late = await client.post("/v1/ingest/sender-report", json=_report(instance="b", dropped=99))
    assert late.json()["stored"] is False
    assert (await _health(client, "snd"))["sender"]["not_delivered"] == 7


@pytest.mark.anyio
async def test_a_project_with_traces_carries_its_sender_and_one_without_reports_none(client):
    span = {
        "id": "00000000-0000-4000-8000-000000000001",
        "trace_id": "00000000-0000-4000-8000-000000000002",
        "name": "turn",
        "span_type": "agent",
        "start_time": datetime.now(timezone.utc).timestamp(),
        "status": "ok",
        "attributes": {"service.name": "with-traces"},
    }
    assert (await client.post("/v1/traces/batch", json={"spans": [span]})).status_code == 200
    assert (await _health(client, "with-traces"))["sender"] is None
    await client.post("/v1/ingest/sender-report", json=_report(project="with-traces", pending=2))
    health = await _health(client, "with-traces")
    assert health["traces_24h"] == 1 and health["sender"]["pending"] == 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    "body",
    [
        _report(lost_somehow=1),  # not a known counter
        _report(dropped=-1),
        {**_report(), "extra": True},
        {**_report(), "project_id": ""},
        {k: v for k, v in _report().items() if k != "started_at"},
    ],
)
async def test_a_report_outside_the_contract_is_refused(client, body):
    assert (await client.post("/v1/ingest/sender-report", json=body)).status_code == 422


@pytest.mark.anyio
async def test_the_start_check_and_the_write_are_one_statement(client, db_engine):
    """Codex review of #132: read-then-write let two overlapping reports both pass the start
    check, and the older could win. The route must not read the row before writing it."""
    from sqlalchemy import event

    statements: list[str] = []

    def record(conn, cursor, statement, *args):
        if "sender_reports" in statement:
            statements.append(" ".join(statement.split()).upper())

    event.listen(db_engine.sync_engine, "before_cursor_execute", record)
    try:
        await client.post("/v1/ingest/sender-report", json=_report(instance="one", dropped=1))
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", record)
    assert len(statements) == 1, statements
    assert statements[0].startswith("INSERT") and "ON CONFLICT" in statements[0]
    assert "WHERE" in statements[0].split("ON CONFLICT", 1)[1]


def test_on_postgres_the_upsert_compiles_with_the_start_condition():
    """The deployed backend runs Postgres; its statement must carry the same guard."""
    from sqlalchemy.dialects import postgresql

    from app.api.ingest_health import upsert_report

    values = {
        "id": "x",
        "project_id": "p",
        "service_instance_id": "",
        "started_at": START,
        "reported_at": START,
        "counters": {},
    }
    sql = " ".join(
        str(upsert_report("postgresql", values).compile(dialect=postgresql.dialect())).split()
    )
    assert "ON CONFLICT (project_id, service_instance_id) DO UPDATE" in sql
    assert "WHERE sender_reports.started_at <= excluded.started_at" in sql


@pytest.mark.anyio
async def test_a_start_with_an_offset_is_compared_in_utc(client):
    """Codex review of #132: SQLite keeps the wall clock and drops the offset, so 13:00+02:00
    (11:00Z) was stored as 13:00 and beat the stored 12:00Z; a late report was accepted."""
    cet = timezone(timedelta(hours=2))
    await client.post("/v1/ingest/sender-report", json=_report(dropped=1))  # started 12:00Z
    late = await client.post(
        "/v1/ingest/sender-report",
        json=_report(started=datetime(2026, 12, 17, 13, 0, tzinfo=cet), dropped=99),
    )
    assert late.json()["stored"] is False
    assert (await _health(client, "snd"))["sender"]["not_delivered"] == 1

    newer = await client.post(
        "/v1/ingest/sender-report",
        json=_report(started=datetime(2026, 12, 17, 15, 0, tzinfo=cet), dropped=5),
    )  # 13:00Z, an hour after the stored start
    assert newer.json()["stored"] is True
    assert (await _health(client, "snd"))["sender"]["not_delivered"] == 5
