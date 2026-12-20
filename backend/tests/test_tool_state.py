"""F-1: a turn's trace tells a blocked tool, an unanswered or denied permission and a failing tool
apart (``app.tool_state``), in the shapes ManitOS sends (``record_tool`` / ``_record_gate``)."""

import time
import uuid

import pytest

from app.metrics_core import TurnSignals
from app.tool_state import derive_tool_state

PROJECT = "tool-state"


def _span(tid, name, span_type, t, *, parent=None, status="ok", attrs=None, sid=None):
    return {
        "id": sid or str(uuid.uuid4()),
        "trace_id": tid,
        "parent_id": parent,
        "name": name,
        "span_type": span_type,
        "start_time": t,
        "end_time": t + 0.2,
        "status": status,
        "attributes": {"service.name": PROJECT, **(attrs or {})},
    }


def _gate(tid, root, t, tool, reason):
    return _span(
        tid,
        f"gate.{tool}",
        "gate",
        t,
        parent=root,
        attrs={
            "gate.name": tool,
            "gate.stage": "tool_policy",
            "gate.status": "stop",
            "gate.reason_codes": [reason],
        },
    )


def _tool(tid, root, t, tool, status):
    return _span(
        tid,
        tool,
        "tool",
        t,
        parent=root,
        status=status,
        attrs={"status": "error" if status == "error" else "success"},
    )


def _approval(tid, root, t, result):
    return _span(
        tid,
        "approval",
        "approval",
        t,
        parent=root,
        attrs={"approval.subject": "tool:email_mcp", "approval.result": result},
    )


def _turn(t0, *children):
    tid, root = str(uuid.uuid4()), str(uuid.uuid4())
    spans = [_span(tid, "manitos.turn.lifecycle", "turn", t0, sid=root)]
    for i, make in enumerate(children):
        spans.append(make(tid, root, t0 + 0.01 * (i + 1)))
    return tid, spans


CASES = {
    "blocked": (
        [lambda tid, r, t: _gate(tid, r, t, "code_safe", "missing_scopes")],
        ("blocked", "none", ["missing_scopes"]),
    ),
    "unanswered": (
        [
            lambda tid, r, t: _approval(tid, r, t, "expired"),
            lambda tid, r, t: _gate(tid, r, t, "email_mcp", "consent_denied"),
        ],
        ("permission_unanswered", "unanswered", []),
    ),
    "denied": (
        [lambda tid, r, t: _gate(tid, r, t, "email_mcp", "consent_denied")],
        ("permission_denied", "denied", []),
    ),
    "executor": (
        [lambda tid, r, t: _tool(tid, r, t, "ocr_local", "error")],
        ("executor_error", "none", []),
    ),
    "ran": (
        [
            lambda tid, r, t: _approval(tid, r, t, "granted"),
            lambda tid, r, t: _tool(tid, r, t, "email_mcp", "ok"),
        ],
        ("ran", "granted", []),
    ),
    "none": ([], ("none", "none", [])),
}


@pytest.mark.anyio
async def test_each_tool_state_reads_back_from_diagnostics_and_the_listing(client):
    t0 = time.time() - 120
    ids = {}
    spans = []
    for i, (key, (children, _)) in enumerate(CASES.items()):
        tid, more = _turn(t0 + i, *children)
        ids[key] = tid
        spans += more
    r = await client.post("/v1/traces/batch", json={"spans": spans})
    assert r.status_code == 200, r.text
    listed = {
        t["id"]: t for t in (await client.get(f"/v1/traces/?project_id={PROJECT}")).json()["traces"]
    }
    for key, (_, (state, permission, reasons)) in CASES.items():
        data = (await client.get(f"/v1/traces/{ids[key]}/diagnostics")).json()
        assert (data["tool_state"], data["permission"], data["blocked_reasons"]) == (
            state,
            permission,
            reasons,
        ), key
        assert (listed[ids[key]]["tool_state"], listed[ids[key]]["permission"]) == (
            state,
            permission,
        ), key
    executor = (await client.get(f"/v1/traces/{ids['executor']}/diagnostics")).json()
    assert executor["tool_calls"] == {"ok": 0, "error": 1}


def _signals(**kw):
    s = TurnSignals(trace_id="t")
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_a_blocked_tool_outranks_a_tool_that_ran_in_the_same_turn():
    s = _signals(
        tool_ok=1,
        gates=[
            {"name": "x", "stage": "tool_policy", "status": "stop", "reason_codes": ["unavailable"]}
        ],
    )
    assert derive_tool_state(s) == ("blocked", "none", ["unavailable"])


def test_a_gate_that_passed_or_is_not_about_tools_blocks_nothing():
    s = _signals(
        tool_ok=1,
        gates=[
            {
                "name": "x",
                "stage": "tool_policy",
                "status": "pass",
                "reason_codes": ["missing_scopes"],
            },
            {
                "name": "coverage",
                "stage": "coverage",
                "status": "stop",
                "reason_codes": ["coverage_below_min"],
            },
        ],
    )
    assert derive_tool_state(s) == ("ran", "none", [])


def test_the_lifecycle_tool_error_flag_counts_only_without_a_tool_span_that_worked():
    assert derive_tool_state(_signals(tool_error=True))[0] == "executor_error"
    assert derive_tool_state(_signals(tool_error=True, tool_ok=1))[0] == "ran"


def test_a_timed_out_consent_reason_code_reads_as_unanswered():
    s = _signals(
        gates=[
            {
                "name": "email_mcp",
                "stage": "tool_policy",
                "status": "stop",
                "reason_codes": ["consent_timeout"],
            }
        ]
    )
    assert derive_tool_state(s) == ("permission_unanswered", "unanswered", [])


@pytest.mark.anyio
async def test_agent_turns_counts_and_filters_by_tool_state(client):
    t0 = time.time() - 60
    blocked, spans = _turn(t0, CASES["blocked"][0][0])
    ran, more = _turn(t0 + 1, *CASES["ran"][0])
    assert (await client.post("/v1/traces/batch", json={"spans": spans + more})).status_code == 200
    data = (await client.get(f"/v1/agent/turns?project_id={PROJECT}")).json()
    assert data["tool_state_counts"] == {"blocked": 1, "ran": 1}
    picked = (await client.get(f"/v1/agent/turns?project_id={PROJECT}&tool_state=blocked")).json()[
        "items"
    ]
    assert [i["trace_id"] for i in picked] == [blocked]
    assert picked[0]["blocked_reasons"] == ["missing_scopes"]
    bad = await client.get(f"/v1/agent/turns?project_id={PROJECT}&tool_state=whatever")
    assert bad.status_code == 422


@pytest.mark.anyio
async def test_a_tool_call_cut_off_by_shutdown_is_not_counted_as_run(client):
    # Tracer.shutdown() exports an open call: status unset, no end, observer.unfinished
    tid, spans = _turn(time.time() - 30)
    cut = _span(
        tid,
        "email_mcp",
        "tool",
        time.time() - 29.9,
        parent=spans[0]["id"],
        status="unset",
        attrs={"observer.unfinished": True},
    )
    cut["end_time"] = None
    assert (await client.post("/v1/traces/batch", json={"spans": spans + [cut]})).status_code == 200
    data = (await client.get(f"/v1/traces/{tid}/diagnostics")).json()
    assert (data["tool_state"], data["tool_calls"]) == ("none", {"ok": 0, "error": 0})
