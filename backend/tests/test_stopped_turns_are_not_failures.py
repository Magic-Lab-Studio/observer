"""A turn the user stopped is cancelled, not failed (step 15): the overview, the metrics and the
failed list agree, and a tool error inside a stopped turn is still a failure."""

from datetime import datetime, timedelta, timezone

import pytest

from app.metrics_core import TurnSignals, compute_metric, is_failed_turn, stopped_turn_ids
from app.models.trace import Span, Trace


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _trace(status: str, *, end_cause: str = "", tool_error: bool = False) -> Trace:
    started = _now() - timedelta(minutes=5)
    return Trace(name="manitos.turn", start_time=started, end_time=started + timedelta(seconds=2),
                 status=status, project_id="manitos", environment="prod", created_at=started,
                 meta={})


def _spans(db, trace: Trace, *, end_cause: str = "", tool_error: bool = False) -> None:
    started = _now() - timedelta(minutes=5)
    if end_cause:
        db.add(Span(trace_id=trace.id, name="turn.end_cause", span_type="event",
                    start_time=started, status="ok", attributes={"end_cause": end_cause}))
    db.add(Span(trace_id=trace.id, name="manitos.turn.lifecycle", span_type="turn",
                start_time=started, status="ok", attributes={"tool_error": tool_error}))


def test_a_stopped_error_is_not_a_failure_and_a_tool_error_is_still_one():
    stopped = TurnSignals(trace_id="a", status="error", end_cause="cancelled")
    stopped_tool = TurnSignals(trace_id="b", status="error", end_cause="cancelled",
                               tool_error=True)
    plain = TurnSignals(trace_id="c", status="error")
    assert not is_failed_turn(stopped)
    assert is_failed_turn(stopped_tool)
    assert is_failed_turn(plain)


def test_error_rate_counts_failures_without_the_stopped_turns():
    turns = [TurnSignals(trace_id="a", status="error", end_cause="cancelled"),
             TurnSignals(trace_id="b", status="error"),
             TurnSignals(trace_id="c", status="ok")]
    assert compute_metric("error_rate", turns) == (1 / 3, 3)


@pytest.mark.anyio
async def test_overview_and_the_stopped_id_query_agree(client, db_session):
    stopped = _trace("error")
    broken = _trace("error")
    stopped_with_tool = _trace("error")
    for trace in (stopped, broken, stopped_with_tool):
        db_session.add(trace)
    await db_session.flush()
    _spans(db_session, stopped, end_cause="cancelled")
    _spans(db_session, stopped_with_tool, end_cause="cancelled", tool_error=True)
    await db_session.commit()

    ids = await stopped_turn_ids(db_session, [stopped.id, broken.id, stopped_with_tool.id])
    assert ids == {stopped.id}
    overview = (await client.get("/v1/analytics/overview?hours=24&project_id=manitos")).json()
    assert overview["total"] == 3
    assert overview["errors"] == 2  # the broken turn and the stopped one with a tool error
