"""Read-only MCP server: let an assistant (Claude, Codex) investigate Observer without screenshots.

``observer-mcp`` speaks MCP over stdio and talks to a running Observer through its HTTP API. It can
only read: every call is a ``GET`` or the metrics query (a ``POST`` that computes, never writes),
and the paths are fixed here. Trace and span **input/output are never returned** unless
``OBSERVER_MCP_CONTENT=1`` is set; what an assistant gets is names, types, status, durations,
attributes, scores and the provider chain: enough to diagnose a failure.

Configure with ``OBSERVER_URL`` (default http://127.0.0.1:8100) and ``OBSERVATORY_API_KEY``.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import os
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from app import build_info
from app.ingest_validation import parse_iso8601

DEFAULT_URL = "http://127.0.0.1:8100"
MAX_SPANS = 200
MAX_ROWS = 100
# pages list_failed_traces reads to refill a window emptied by cancelled turns
FAILED_PAGES = 5
_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
# When this process started. A file under app/ changed after this means the code here is older.
_PROCESS_STARTED = datetime.now(timezone.utc)
_APP_DIR = Path(__file__).resolve().parents[1]
# The build of this server, read at its start-up (the same way the backend reads its own)
_OWN_COMMIT = build_info.BUILD_COMMIT


class ObserverReadError(RuntimeError):
    """Observer answered with an error or could not be reached (the message is safe to show)."""


def content_enabled() -> bool:
    return os.getenv("OBSERVER_MCP_CONTENT", "").strip().lower() in {"1", "true", "yes", "on"}


def _package_version() -> str:
    try:
        return importlib.metadata.version("magic-lab-observer-backend")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _sources_newer_than_start() -> list[str]:
    started = _PROCESS_STARTED.timestamp()
    return [
        str(path.relative_to(_APP_DIR))
        for path in sorted(_APP_DIR.rglob("*.py"))
        if path.stat().st_mtime > started
    ]


def server_build() -> dict[str, Any]:
    newer = _sources_newer_than_start()
    return {
        "package_version": _package_version(),
        "commit": _OWN_COMMIT,
        "started_at": _PROCESS_STARTED.isoformat(),
        "stale_sources": newer[:10],
        "stale_source_count": len(newer),
    }


class ObserverReader:
    """HTTP access limited to reading. There is no method that writes."""

    def __init__(
        self,
        url: str = DEFAULT_URL,
        api_key: str = "",
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=url.rstrip("/"),
            headers=headers,
            timeout=timeout,
            trust_env=False,
            transport=transport,
        )

    async def get(self, path: str, **params: Any) -> Any:
        clean = {k: v for k, v in params.items() if v is not None}
        return await self._send("GET", path, params=clean or None)

    async def query(self, body: Mapping[str, Any]) -> Any:
        """``POST /v1/analytics/query``: computes aggregates, changes nothing."""
        return await self._send("POST", "/v1/analytics/query", json=dict(body))

    async def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ObserverReadError(f"Observer unreachable ({exc.__class__.__name__})") from exc
        if response.status_code >= 400:
            raise ObserverReadError(f"{method} {path} answered {response.status_code}")
        return response.json()

    async def aclose(self) -> None:
        await self._client.aclose()


# ── shaping: compact, content-free views ──────────────────────────────────────

# Attributes an assistant may see. An allow-list, not a deny-list: trace attributes and metadata are
# whatever the sender put there (keys, paths, private text, even instructions aimed at the
# assistant), so anything not named here is withheld unless OBSERVER_MCP_CONTENT=1.
SAFE_ATTRIBUTES = frozenset(
    {
        "backend",
        "model",
        "language",
        "intent",
        "status",
        "mode",
        "source",
        "reason",
        "engine",
        "local_fallback",
        "finish_reason",
        "answered_by",
        "attempts_text",
        "attempt_count",
        "cloud_out_text",
        "llm_truncated",
        "llm_degraded",
        "tool_error",
        "duration_ms",
        "ttft_ms",
        "latency_ms",
        "confidence",
        "visible_len",
        "stage_prefix",
        "end_cause",
        "http_status",
        "gen_ai.operation.name",
        "gen_ai.system",
        "gen_ai.provider.name",
        "gen_ai.tool.name",
        "gen_ai.agent.name",
        "gen_ai.request.model",
        "gen_ai.response.model",
    }
)
_SAFE_PREFIXES = ("gen_ai.usage.",)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
_MAX_TEXT = 200


def safe_text(value: Any, limit: int = _MAX_TEXT) -> str:
    """Short single-line text: control characters and line breaks become spaces."""
    return _CONTROL.sub(" ", str(value))[:limit].strip()


def _safe_scalar(value: Any) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return safe_text(value)
    return _DROP


_DROP = object()


def safe_attributes(attrs: Mapping[str, Any] | None) -> dict[str, Any]:
    """Only allow-listed keys, scalar values, bounded single-line strings."""
    out: dict[str, Any] = {}
    for key, value in (attrs or {}).items():
        if key not in SAFE_ATTRIBUTES and not str(key).startswith(_SAFE_PREFIXES):
            continue
        if isinstance(value, dict) and key == "stage_timings_ms":
            continue
        scalar = _safe_scalar(value)
        if scalar is not _DROP:
            out[str(key)[:80]] = scalar
    return out


def safe_metadata(meta: Mapping[str, Any] | None) -> dict[str, Any]:
    """Trace metadata: the allow-listed scalars plus per-stage timings (numbers only)."""
    out = safe_attributes(meta)
    stages = (meta or {}).get("stage_timings_ms")
    if isinstance(stages, dict):
        out["stage_timings_ms"] = {
            safe_text(k, 60): v
            for k, v in list(stages.items())[:40]
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
    return out


def _ms(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    try:
        delta = parse_iso8601(end) - parse_iso8601(start)
    except ValueError:
        return None
    return round(delta.total_seconds() * 1000.0, 1)


MAX_PAIR_KEYS = 12
MAX_PAIR_VALUES = 20


def _pairs(value: Any) -> dict[str, list[str]]:
    """A trace's correlation ids or version keys (step 16), single-line and bounded."""
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, list[str]] = {}
    for key, values in list(value.items())[:MAX_PAIR_KEYS]:
        if not isinstance(values, list):
            continue
        texts = [safe_text(v, 128) for v in values[:MAX_PAIR_VALUES] if isinstance(v, str)]
        if texts:
            out[safe_text(key, 60)] = texts
    return out


def trace_row(trace: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": trace.get("id"),
        "name": safe_text(trace.get("name") or "", 120),
        "status": trace.get("status"),
        "project_id": safe_text(trace.get("project_id") or "", 128) or None,
        "environment": trace.get("environment"),
        "created_at": trace.get("created_at"),
        "duration_ms": _ms(trace.get("start_time"), trace.get("end_time")),
        "correlation": _pairs(trace.get("correlation")),
        "version": _pairs(trace.get("version")),
    }


def span_view(span: Mapping[str, Any], *, content: bool) -> dict[str, Any]:
    out = {
        "id": span.get("id"),
        "parent_id": span.get("parent_id"),
        "name": safe_text(span.get("name") or "", 120),
        "type": safe_text(span.get("span_type") or "", 50),
        "status": span.get("status"),
        "duration_ms": _ms(span.get("start_time"), span.get("end_time")),
        "attributes": (
            span.get("attributes") or {} if content else safe_attributes(span.get("attributes"))
        ),
        "tokens_input": span.get("tokens_input"),
        "tokens_output": span.get("tokens_output"),
        "cost_usd": span.get("cost_usd"),
    }
    if content:
        out["input"], out["output"] = span.get("input"), span.get("output")
    return out


def dataset_view(data: Mapping[str, Any], *, content: bool) -> dict[str, Any]:
    """A dataset without what a person typed into it (notes, the phrases a reply must contain):
    those are shown as counts unless content is enabled."""
    out = dict(data)
    items = []
    for item in data.get("items", []):
        item = dict(item)
        item["tags"] = [safe_text(t, 60) for t in item.get("tags") or []]
        if not content:
            item.pop("notes", None)
            text = (item.get("expect") or {}).get("text") or {}
            item["expect"] = {
                **(item.get("expect") or {}),
                "text": {k: len(v or []) for k, v in text.items()},
            }
        items.append(item)
    out["items"] = items
    if not content:
        out["description"] = None
    return out


def evaluation_view(ev: Mapping[str, Any]) -> dict[str, Any]:
    result = ev.get("result") if isinstance(ev.get("result"), dict) else {}
    return {
        "type": ev.get("evaluator_type"),
        "score": ev.get("score"),
        "grade": result.get("grade"),
        "passed": result.get("passed"),
        "health": result.get("health"),
        "correctness": result.get("correctness"),
        "criteria": [
            {k: c.get(k) for k in ("name", "score", "detail")}
            for c in result.get("criteria", [])
            if isinstance(c, dict)
        ],
    }


def governance_view(listing: Mapping[str, Any]) -> dict[str, Any]:
    """A /v1/governance listing with every string single-line and bounded (the API already keeps
    only the contract's attribute keys and never returns input/output)."""

    def clean(value: Any) -> Any:
        if isinstance(value, list):
            return [v for v in (_safe_scalar(x) for x in value[:24]) if v is not _DROP]
        scalar = _safe_scalar(value)
        return None if scalar is _DROP else scalar

    items = []
    for item in listing.get("items") or []:
        row = {k: clean(v) for k, v in item.items() if k != "attributes"}
        row["attributes"] = {
            safe_text(k, 80): clean(v) for k, v in (item.get("attributes") or {}).items()
        }
        items.append(row)
    return {**{k: v for k, v in listing.items() if k != "items"}, "items": items}


def trace_detail(
    trace: Mapping[str, Any],
    spans: list[Mapping[str, Any]],
    evaluations: list[Mapping[str, Any]],
    *,
    content: bool,
) -> dict[str, Any]:
    views = [span_view(s, content=content) for s in spans[:MAX_SPANS]]
    chain = next((s for s in views if s["name"] == "llm.chain"), None)
    tools = [
        {"name": s["name"], "status": s["status"], "duration_ms": s["duration_ms"]}
        for s in views
        if s["type"] == "tool"
    ]
    detail = trace_row(trace)
    detail.update(
        {
            "session_id": trace.get("session_id"),
            "metadata": (trace.get("metadata") or {})
            if content
            else safe_metadata(trace.get("metadata")),
            "provider_chain": (chain or {}).get("attributes", {}).get("attempts_text"),
            "answered_by": (chain or {}).get("attributes", {}).get("answered_by"),
            "tools": tools,
            "evaluations": [evaluation_view(e) for e in evaluations],
            "spans": views,
            "spans_truncated": len(spans) > MAX_SPANS,
            "content_included": content,
        }
    )
    return detail


# ── the server ────────────────────────────────────────────────────────────────


async def _end_cause(reader: ObserverReader, trace_id: str) -> tuple[str, bool]:
    """How a turn ended (its turn.end_cause event) and whether a tool failed in it."""
    spans = await reader.get(f"/v1/traces/{trace_id}/spans")
    cause, tool_error = "", False
    for span in spans if isinstance(spans, list) else []:
        attrs = span.get("attributes") or {}
        if span.get("name") == "turn.end_cause":
            cause = str(attrs.get("end_cause") or "").strip().lower()[:40]
        if attrs.get("tool_error") is True:
            tool_error = True
    return cause, tool_error


def build_server(reader: ObserverReader) -> FastMCP:
    mcp = FastMCP(
        "observer",
        instructions=(
            "Read-only access to an Observer instance: traces of an AI agent, health and quality "
            "scores, provider fallbacks, alerts, test-case datasets and version comparisons. Start "
            "with observer_overview, then list_failed_traces, then get_trace for one failure."
        ),
    )

    def tool(fn):
        return mcp.tool(annotations=_READ_ONLY)(fn)

    @tool
    async def observer_overview(hours: int = 24, project_id: str = "manitos") -> dict[str, Any]:
        """Health at a glance: turn quality over the last `hours` and the open alerts."""
        quality = await reader.get(
            "/v1/analytics/manitos-quality", hours=hours, project_id=project_id
        )
        alerts = await reader.get("/v1/alerts/events", state="open", limit=20)
        build = server_build()
        backend = await reader.get("/")
        backend_version, backend_build = "unknown", None
        if isinstance(backend, dict):
            backend_version = str(backend.get("version") or "unknown")
            backend_build = backend.get("build") or None
        warnings = []
        if build["commit"] and backend_build and backend_build != build["commit"]:
            warnings.append(
                f"Este servidor MCP es de la compilación {build['commit']} y el backend de la "
                f"{backend_build}: reconecta con /mcp."
            )
        if build["stale_source_count"]:
            count, started = build["stale_source_count"], build["started_at"]
            warnings.append(
                f"Este servidor MCP arrancó a las {started} y {count} archivo(s) de su código "
                "han cambiado desde entonces: reconecta con /mcp."
            )
        if backend_version != build["package_version"]:
            warnings.append(
                f"Este servidor MCP es la versión {build['package_version']} y el backend es "
                f"{backend_version}: reconecta con /mcp."
            )
        return {
            "quality": quality,
            "open_alerts": alerts,
            "server": build,
            "backend": {"version": backend_version, "build": backend_build},
            "warnings": warnings,
        }

    @tool
    async def list_traces(
        status: str | None = None,
        environment: str | None = None,
        project_id: str | None = None,
        search: str | None = None,
        correlation_id: str | None = None,
        version: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Recent traces, newest first (status: ok | error). Metadata only.

        correlation_id finds the traces another system named: a job, a run, a conversation, a
        session or turn, or the trace id itself. version finds the traces a commit (short or
        full hash), branch, service version or Observer build produced. Each trace carries its
        correlation ids and version keys."""
        data = await reader.get(
            "/v1/traces/",
            status=status,
            environment=environment,
            project_id=project_id,
            search=search,
            correlation_id=correlation_id,
            version=version,
            limit=max(1, min(limit, MAX_ROWS)),
        )
        return {"traces": [trace_row(t) for t in data.get("traces", [])]}

    @tool
    async def list_failed_traces(
        limit: int = 20, health_below: float = 0.6, project_id: str = "manitos"
    ) -> dict[str, Any]:
        """Traces that failed: status=error, plus turns whose operational-health score fell below
        `health_below` (rule-based evaluation). Each row says why."""
        limit = max(1, min(limit, MAX_ROWS))
        kept: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()
        stopped_early = False
        errors_done = low_done = False
        # Cancelled turns are dropped after the fetch, so a page of them would leave older real
        # failures out of reach (the tool has no offset; PR #126 review): fetch further pages
        # until `limit` failures are kept or both sources run out, at most FAILED_PAGES pages.
        for page in range(FAILED_PAGES):
            offset = page * limit
            errors = (
                {"traces": []}
                if errors_done
                else await reader.get(
                    "/v1/traces/",
                    status="error",
                    project_id=project_id,
                    limit=limit,
                    offset=offset,
                )
            )
            low = (
                {"evaluations": []}
                if low_done
                else await reader.get(
                    "/v1/evaluations/",
                    evaluator_type="rule_based",
                    max_score=health_below,
                    limit=limit,
                    offset=offset,
                )
            )
            errors_done = errors_done or len(errors.get("traces", [])) < limit
            low_done = low_done or len(low.get("evaluations", [])) < limit
            rows: dict[str, dict[str, Any]] = {}
            for trace in errors.get("traces", []):
                if trace["id"] not in seen:
                    rows[trace["id"]] = {**trace_row(trace), "reasons": ["trace status is error"]}
            for ev in low.get("evaluations", []):
                if ev["trace_id"] in seen:
                    continue
                row = rows.setdefault(ev["trace_id"], {"id": ev["trace_id"], "reasons": []})
                view = evaluation_view(ev)
                row["reasons"].append(f"health score {view['score']} (grade {view['grade']})")
                row["health_score"] = view["score"]
            for trace_id, row in rows.items():
                if len(kept) >= limit:
                    stopped_early = True
                    break  # enough failures found: stop before asking for more spans
                seen.add(trace_id)
                cause, tool_error = await _end_cause(reader, trace_id)
                if cause == "cancelled" and not tool_error:
                    continue  # the user stopped it: not a failure (decided 2026-11-05)
                if tool_error:
                    row["reasons"].insert(0, "tool error")
                elif cause:
                    row["reasons"].insert(0, f"end cause {cause}")
                kept[trace_id] = row
            if len(kept) >= limit or (errors_done and low_done):
                break
        complete = errors_done and low_done and not stopped_early
        out: dict[str, Any] = {
            "count": len(kept),
            "complete": complete,
            "traces": list(kept.values()),
        }
        if not complete:
            out["note"] = (
                f"count is the failures found before the limit of {limit}; there may be more"
            )
        return out

    @tool
    async def get_trace(trace_id: str) -> dict[str, Any]:
        """One trace in full detail without its text: spans (name, type, status, duration,
        attributes), tools called, the provider chain, and its scores. Input/output are omitted
        unless the server runs with OBSERVER_MCP_CONTENT=1."""
        trace = await reader.get(f"/v1/traces/{trace_id}")
        spans = await reader.get(f"/v1/traces/{trace_id}/spans")
        evaluations = await reader.get(f"/v1/traces/{trace_id}/evaluations")
        return trace_detail(trace, spans, evaluations, content=content_enabled())

    @tool
    async def list_alerts(state: str | None = None) -> dict[str, Any]:
        """Alert events (state: open | resolved) and how many are open."""
        return await reader.get("/v1/alerts/events", state=state, limit=50)

    @tool
    async def list_denials(
        hours: int = 24, outcome: str = "denied", tool_name: str | None = None
    ) -> dict[str, Any]:
        """Security checks that stopped (outcome="denied") or paused (outcome="asked") an action:
        the tool, the reason code and the capability classes involved."""
        listing = await reader.get(
            "/v1/governance/denials", hours=hours, outcome=outcome, tool=tool_name, limit=MAX_ROWS
        )
        return governance_view(listing)

    @tool
    async def list_decisions(
        hours: int = 24, kind: str | None = None, final_by: str | None = None
    ) -> dict[str, Any]:
        """Decisions (kind: intent | tool_select | escalate | gate) with the options, the choice or
        an abstention, the confidence, the backend and model, and who settled it (final_by)."""
        listing = await reader.get(
            "/v1/governance/decisions", hours=hours, kind=kind, final_by=final_by, limit=MAX_ROWS
        )
        return governance_view(listing)

    @tool
    async def list_datasets() -> dict[str, Any]:
        """Test-case datasets with their case counts."""
        listed = await reader.get("/v1/datasets")
        keep_text = content_enabled()
        return {
            "datasets": [
                {
                    **d,
                    "name": safe_text(d.get("name") or "", 120),
                    "description": d.get("description") if keep_text else None,
                }
                for d in listed
            ]
        }

    @tool
    async def get_dataset(dataset_id: str) -> dict[str, Any]:
        """A dataset with its cases: what was observed and what each case expects."""
        data = await reader.get(f"/v1/datasets/{dataset_id}")
        return dataset_view(data, content=content_enabled())

    @tool
    async def list_runs(dataset_id: str) -> dict[str, Any]:
        """Runs of a dataset (one per agent version), newest first, with pass/fail/unknown."""
        return {"runs": await reader.get(f"/v1/datasets/{dataset_id}/runs")}

    @tool
    async def compare_runs(
        dataset_id: str, base_run_id: str, candidate_run_id: str
    ) -> dict[str, Any]:
        """Case-by-case difference between two runs: regressed, improved, same, unknown, missing,
        with health and duration deltas."""
        return await reader.get(
            f"/v1/datasets/{dataset_id}/compare", base=base_run_id, candidate=candidate_run_id
        )

    @tool
    async def metrics_schema() -> dict[str, Any]:
        """Views, measures, dimensions and aggregations that query_metrics accepts."""
        return await reader.get("/v1/analytics/query/schema")

    @tool
    async def query_metrics(
        view: str,
        metrics: list[dict[str, str]],
        dimensions: list[str] | None = None,
        filters: list[dict[str, Any]] | None = None,
        hours: int = 24,
        granularity: str | None = None,
        row_limit: int = 50,
    ) -> dict[str, Any]:
        """Aggregate metrics (see metrics_schema), e.g. view="turns", metrics=[{"measure":
        "duration_ms", "aggregation": "p95"}], dimensions=["model"]. Read-only."""
        body: dict[str, Any] = {
            "view": view,
            "metrics": metrics,
            "dimensions": dimensions or [],
            "filters": filters or [],
            "hours": hours,
            "row_limit": max(1, min(row_limit, MAX_ROWS)),
        }
        if granularity:
            body["granularity"] = granularity
        return await reader.query(body)

    return mcp


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="observer-mcp", description="Read-only MCP server for an Observer instance (stdio)."
    )
    parser.add_argument("--url", default=os.getenv("OBSERVER_URL", DEFAULT_URL))
    parser.add_argument("--api-key", default=os.getenv("OBSERVATORY_API_KEY", ""))
    args = parser.parse_args(argv)
    build_server(ObserverReader(args.url, args.api_key)).run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
