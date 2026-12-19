# Agent span contract (`observer.agent.v1`)

An agent tells Observer **how a turn ended and why** with plain span attributes. Observer then
answers "why did the agent not answer?" on the trace page, in Explore and in alerts, without
reading any content.

The contract works on every ingestion path: the SDK batch (`/v1/traces/batch`), OTLP and the
ManitOS envelope. Every key is metadata (names, codes, counts, ids), so it is kept under the
`metadata` capture mode. Unknown keys are ignored, never rejected; the contract only grows.
`GET /v1/agent/contract` returns it as data.

## Outcome of a turn

| Attribute | Value |
|---|---|
| `observer.outcome` | `answered`, `degraded`, `abstained`, `clarification`, `refused`, `failed`, `cancelled` |
| `observer.outcome.reason` | a short reason code, e.g. `coverage_below_min` |
| `observer.task` | the kind of task, e.g. `support_answer` (an Explore dimension) |
| `user.id` / `enduser.id` | an opaque user id |

Set them on the root span. When a turn does not declare its outcome, Observer derives it on read.
In order, the first rule that applies wins:

1. **`observer.outcome`** on a span. The root span's value wins; otherwise the span that ended
   last.
2. The `kind` of a **`close`** span (`answer`, `clarify`, `abstain`, `refuse`, `fail`, `cancel`).
3. A trace in **error** is `failed`. A turn stopped by the user or the caller usually ends in
   error too; declare it `cancelled` (rule 1 or 2) so it does not count as a failure.
4. A **degraded** reply is `degraded`: the ManitOS degraded or truncated flags, or the **last**
   LLM span cut off by its token limit (`length` / `max_tokens`). An early cut-off the agent
   recovered from does not count.
5. **`answered`** needs positive evidence: a ManitOS `model.answered` span, or the last LLM span
   finished with `stop` / `end_turn` on a trace that did not fail.
6. Otherwise the outcome is **`unknown`**. An ok trace is not counted as an answer.

The reason comes from `observer.outcome.reason`, else the close span's `reason_code`, else the
reason codes of the last gate that stopped the turn (only for turns that did not answer). Every turn reports which rule gave its
outcome (`outcome_source`: `attribute`, `close`, `status`, `flags`, `evidence`, `none`).

**Abstained with evidence:** a turn that abstained although its retrieval returned passages. It
is usually a gate that is too strict. It is flagged on the turn and has its own alert metric.

## What happened to the tools

A blocked tool, a permission nobody answered and a tool that ran and failed all leave a turn without
the tool's result, and the reply reads the same. Each turn gets a `tool_state`, the first that
applies:

| `tool_state` | Evidence |
| -- | -- |
| `blocked` | a `gate` that stopped a tool (stage `tool_policy`, `tool`, `permission` or `consent`) for a reason other than permission; `blocked_reasons` lists the codes (`missing_scopes`, `unavailable`, `offline`, …) |
| `permission_unanswered` | an `approval` span with `approval.result` `expired`, or a tool gate with `consent_expired`, `consent_timeout`, `consent_unanswered` or `approval_expired` |
| `permission_denied` | `approval.result` `denied`, or a tool gate with `consent_denied` or `approval_denied` |
| `executor_error` | a `tool` span in `error` (the call ran and failed), or the ManitOS lifecycle flag `tool_error` when no tool span worked |
| `ran` | tool spans, none in error |
| `none` | no tool span, no tool gate |

`permission` is `unanswered`, `denied`, `granted` or `none`, and `tool_calls` counts the calls that
ran (`ok`, `error`). Only names and codes: no arguments, no results.

A sender that asks for permission and gets no answer should say so (`approval.result: expired` or
the reason code `consent_timeout`): with only `consent_denied` the Observer cannot tell a user who
said no from one who never answered.

## Declaring an abstention

A model that answers "I could not find that" and finishes with `stop` is, by rule 5, an
`answered` turn: Observer does not read the reply to guess what it meant. That keeps outcomes
working under the `metadata` capture mode and in any language, but it means an abstention is only
seen when the agent says so. **Declare it where the agent decides it**, with `agent.close("abstain",
reason)` (or `agent.outcome("abstained", reason)` on the root span). Three places to do it:

1. **A gate before the model.** The agent checks its evidence first and does not ask the model
   when it is not enough:

   ```python
   with agent.retrieval("kb") as r:
       passages = search(question)
       r.found(len(passages), sources=[p.id for p in passages])
   with agent.gate("coverage") as g:
       if not passages:
           g.stop("no_passages")
           agent.close("abstain", "no_passages")
           return NO_ANSWER_TEXT
   ```

2. **A tool the model calls when it cannot answer.** Offer a `cannot_answer(reason)` tool next to
   the others and tell the model to call it instead of writing a refusal; the agent closes the
   turn when it does:

   ```python
   for call in reply.tool_calls:
       if call.function.name == "cannot_answer":
           reason = json.loads(call.function.arguments).get("reason", "no_source")
           agent.close("abstain", reason[:40])
           return NO_ANSWER_TEXT
   ```

3. **A field in a structured reply.** When the model already returns JSON, add
   `"answered": true|false` and close with `abstain` when it is false.

The reason is a short code (`no_passages`, `price_not_in_docs`), not a sentence. Declared
abstentions feed `outcome_abstained_rate`, and one whose retrieval did return passages is flagged
**abstained with evidence**, the usual sign of a retrieval or gate defect.

## Agent spans

The span type comes from the transport's span type (SDK batch, ManitOS envelope). OTLP has no
span type, so set `observer.span.type` there. OpenInference `RETRIEVER` spans count as
`retrieval`.

| Type | Keys |
|---|---|
| `decision` | `decision.kind`, `decision.options`, `decision.choice`, `decision.rejected` (`name:reason_code` items), `decision.scores`, `decision.confidence`, `decision.final_by` |
| `tool` | `tool.name`, `tool.arg_names`, `tool.result_size`, `tool.error_code`, `tool.args_digest`, `tool.call_id` |
| `retrieval` | `retrieval.name`, `retrieval.passages`, `retrieval.sources` (ids, not URLs), `retrieval.top_score`, `retrieval.index` |
| `gate` | `gate.name`, `gate.stage`, `gate.status` (`pass`, `stop`, `skip`), `gate.requirement`, `gate.reason_codes` |
| `verification` | `verification.claims_accepted`, `verification.claims_rejected`, `verification.claims_pruned`, `verification.reason_codes` |
| `replan` | `replan.reason`, `replan.attempt` |
| `close` | `close.kind` (`answer`, `clarify`, `abstain`, `refuse`, `fail`), `close.reason_code` |

`observer.depends_on` on a span names the span ids it needs. Step 14 of the roadmap uses it to
tell calls that must run in sequence from calls that could run in parallel.

Reason codes can be a list or a comma-separated string. Keep values short: a code, not a sentence.
Argument values, passages and replies are content and belong in the span's input and output,
where the capture mode decides what is stored.

## From the SDKs

Python, `llm_observatory.agent`: context managers that open a child span of the current one with
the contract's type and keys, and keep it current while the block runs. An exception marks the
span as an error and propagates.

```python
from llm_observatory import agent, trace

@trace(name="turn", span_type="agent")
def answer(question):
    agent.set_task("support_answer")
    with agent.decision("route", ["billing", "orders"]) as d:
        d.choose("orders", rejected={"billing": "low_score"})
    with agent.retrieval("kb") as r:
        r.found(4, sources=["kb:12", "kb:40"])
    with agent.gate("coverage") as g:
        g.stop("coverage_below_min")      # a block that ends without a verdict passed
    agent.close("abstain")                # or agent.outcome("answered") on the root span
```

Also `agent.tool_call(name, arg_names)` (`.result(size=, error_code=)`), `agent.verification()`
(`.result(accepted, rejected, pruned, reason_codes)`), `agent.replan(reason)` and
`agent.set_user(id)`. `Tracer(attributes={...})` adds attributes to every span.

TypeScript: `outcomeAttributes`, `gateAttributes`, `decisionAttributes`, `retrievalAttributes`,
`toolAttributes`, `verificationAttributes`, `replanAttributes` and `closeAttributes` return the
keys (with `observer.span.type`) to merge into a span's attributes.

## Where it shows

- **Dashboard:** a "why" panel on the trace page (outcome, source, reason, the tool state, the gate
  that stopped the turn), an outcome chip and a tool-state chip (blocked, permission unanswered or
  denied, tool failed) in the trace list, and "How turns ended" on Overview for the selected
  project.
- **`GET /v1/agent/turns?project_id=…&hours=…[&outcome=…][&tool_state=…]`**: each turn's outcome,
  source, reason, gates, retrieved passage count and tool fields, plus the counts per outcome
  (`counts`) and per tool state (`tool_state_counts`).
- **`GET /v1/traces/`**: each listed trace carries `outcome`, `tool_state` and `permission`.
- **`GET /v1/traces/{id}/diagnostics`**: the same fields for one trace, next to the repeated-call
  warning.
- **`GET /v1/governance/turns/{id}`**: retrieval, gate, verification, replan and close steps in
  the turn's path, by stored type or by `observer.span.type`. ManitOS steps are unchanged.
- **Explore** (turns view):
  - measures `answered`, `abstained`, `clarification`, `refused`, `failed`, `cancelled`,
    `outcome_degraded`
    and `abstained_with_evidence` (0/1 each);
  - dimensions `outcome`, `outcome_source` and `task`.
- **Alert metrics:**
  - `outcome_<outcome>_rate` for each outcome, and `outcome_unknown_rate`. Every turn is in the
    denominator, so the rates add up to 1.
  - `abstained_with_evidence_rate`: the share of abstentions whose retrieval did return
    passages.

## Example (OTLP attributes)

```text
root      observer.task=support_answer  user.id=u-41
retrieval observer.span.type=retrieval  retrieval.passages=4  retrieval.sources=[kb:12, kb:40]
gate      observer.span.type=gate  gate.name=coverage  gate.status=stop  gate.reason_codes=[coverage_below_min]
close     observer.span.type=close  close.kind=abstain
```

Observer reports this turn as `abstained`, source `close`, reason `coverage_below_min`, and flags
it as abstained with evidence.

The synthetic orchestrator in [`examples/orchestrator`](../examples/orchestrator) plants every
outcome and checks Observer's answer:

```bash
python examples/orchestrator/run_bed.py --endpoint http://127.0.0.1:8000
```
