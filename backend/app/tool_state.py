"""What happened to a turn's tools, and to the permission they asked for (``observer.agent.v1``).

A blocked tool, a permission nobody answered and a tool that ran and failed all leave a turn
without the tool's result, and read the same in the reply. They need different fixes: a connector
or a scope, the user's answer, the tool itself. Derived on read from the turn's spans, like the
outcome (``app.outcomes``):

* ``tool`` spans: one per call that ran; ``status`` ``error`` is the executor failing;
* ``gate`` spans that stopped a tool (stage ``tool_policy``, ``tool``, ``permission`` or
  ``consent``, or a permission reason code): the call never ran, and the reason codes say why;
* ``approval`` spans (governance types): ``approval.result`` ``granted``, ``denied`` or
  ``expired`` (asked, never answered).

``tool_state``, first that applies: ``blocked`` (a gate stopped a tool for a reason other than
permission), ``permission_unanswered``, ``permission_denied``, ``executor_error`` (a tool span in
error, or the ManitOS lifecycle flag ``tool_error`` when no tool span says so), ``ran``, ``none``.
``permission``: ``unanswered``, ``denied``, ``granted`` or ``none``, from approvals and gate codes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.metrics_core import TurnSignals

TOOL_STATES = (
    "blocked",
    "permission_unanswered",
    "permission_denied",
    "executor_error",
    "ran",
    "none",
)
PERMISSIONS = ("unanswered", "denied", "granted", "none")

_TOOL_STAGES = {"tool_policy", "tool", "permission", "consent"}
DENIED_CODES = frozenset({"consent_denied", "approval_denied", "permission_denied"})
UNANSWERED_CODES = frozenset(
    {
        "consent_expired",
        "consent_timeout",
        "consent_unanswered",
        "approval_expired",
        "approval_timeout",
        "permission_unanswered",
    }
)
_APPROVAL_RESULT = {"granted": "granted", "denied": "denied", "expired": "unanswered"}


def _tool_gates(gates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for g in gates:
        if g.get("status") != "stop":
            continue
        codes = set(g.get("reason_codes") or [])
        if g.get("stage") in _TOOL_STAGES or codes & (DENIED_CODES | UNANSWERED_CODES):
            out.append(g)
    return out


def derive_tool_state(s: TurnSignals) -> tuple[str, str, list[str]]:
    """``(tool_state, permission, blocked_reasons)`` of one turn."""
    answers = {_APPROVAL_RESULT[r] for r in s.approvals if r in _APPROVAL_RESULT}
    blocked: list[str] = []
    for g in _tool_gates(s.gates):
        codes = list(g.get("reason_codes") or []) or ["blocked"]
        for code in codes:
            if code in UNANSWERED_CODES:
                answers.add("unanswered")
            elif code in DENIED_CODES:
                answers.add("denied")
            elif code not in blocked:
                blocked.append(code)
    permission = next((p for p in PERMISSIONS if p in answers), "none")
    if blocked:
        state = "blocked"
    elif permission == "unanswered":
        state = "permission_unanswered"
    elif permission == "denied":
        state = "permission_denied"
    elif s.tool_failed or (s.tool_error and not s.tool_ok):
        state = "executor_error"
    elif s.tool_ok:
        state = "ran"
    else:
        state = "none"
    return state, permission, blocked


def tool_state_fields(s: TurnSignals) -> dict[str, Any]:
    """The tool fields of one turn, as the API returns them."""
    return {
        "tool_state": s.tool_state,
        "permission": s.permission,
        "blocked_reasons": list(s.blocked_reasons),
        "tool_calls": {"ok": s.tool_ok, "error": s.tool_failed},
    }
