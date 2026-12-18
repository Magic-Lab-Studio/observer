"""``observer-ingest --loki-url``: events from a Grafana Loki range query (roadmap step 11).

Each log line is one JSON event, mapped like a JSONL file (``app/event_mapping.py``).
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.event_mapping import read_jsonl


class LokiError(Exception):
    """The query could not be read (``observer-ingest`` exits 2)."""


_DURATION = re.compile(r"^(\d+)([smhd])$")
_UNIT_S = {"s": 1, "m": 60, "h": 3600, "d": 86400}
LOKI_PAGE = 5000  # Loki's default max_entries_limit_per_query
MAX_EVENTS = 1_000_000


def parse_since(text: str) -> int:
    """``30m``, ``24h``, ``7d`` as seconds."""
    match = _DURATION.match(text.strip())
    if not match or int(match.group(1)) <= 0:
        raise LokiError(f"--since must look like 30m, 24h or 7d (got {text!r})")
    return int(match.group(1)) * _UNIT_S[match.group(2)]


class LokiSource:
    """Events from a Grafana Loki range query (``GET /loki/api/v1/query_range``), oldest first.

    Each log line is one JSON event; a line that is not JSON counts as a bad line. Pages of
    ``page`` entries are read forward from ``start_ns`` to ``end_ns`` (nanoseconds since the
    epoch, end exclusive). Loki's start is inclusive, so the next page starts at the last
    timestamp read and the entries already seen at that instant are skipped; a page that brings
    nothing new moves one nanosecond on, so the read always ends. A token (``LOKI_TOKEN``) goes
    as a bearer header and a tenant as ``X-Scope-OrgID``; neither is ever printed.
    """

    def __init__(
        self,
        url: str,
        query: str,
        start_ns: int,
        end_ns: int,
        *,
        page: int = LOKI_PAGE,
        max_events: int = MAX_EVENTS,
        token: str = "",
        tenant: str = "",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not query.strip():
            raise LokiError("--loki-query is empty")
        if end_ns <= start_ns:
            raise LokiError("the Loki range is empty: --end must be after --start")
        self.url, self.query = url.rstrip("/"), query
        self.start_ns, self.end_ns = start_ns, end_ns
        self.page, self.max_events = page, max_events
        self.headers = {}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        if tenant:
            self.headers["X-Scope-OrgID"] = tenant
        self.transport = transport

    def _page(self, client: httpx.Client, start: int) -> list[tuple[int, str, str]]:
        """Entries ``(ns, stream, line)`` sorted by time. ``stream`` (the labels, canonical) is part
        of an entry's identity: two streams may hold the same line at the same instant."""
        params = {
            "query": self.query,
            "start": str(start),
            "end": str(self.end_ns),
            "limit": str(self.page),
            "direction": "forward",
        }
        try:
            response = client.get("/loki/api/v1/query_range", params=params)
        except httpx.HTTPError as exc:
            raise LokiError(f"Loki unreachable at {self.url}: {exc.__class__.__name__}") from None
        if response.status_code != 200:
            raise LokiError(f"Loki answered {response.status_code}: {response.text[:300]}")
        try:
            data = response.json()["data"]
        except (ValueError, KeyError, TypeError):
            raise LokiError("Loki answered something that is not a query result") from None
        if data.get("resultType") != "streams":
            raise LokiError("the Loki query must select log lines (a log query, not a metric)")
        entries: list[tuple[int, str, str]] = []
        for stream in data.get("result") or []:
            labels = json.dumps(stream.get("stream") or {}, sort_keys=True)
            for value in stream.get("values") or []:
                if isinstance(value, list) and len(value) >= 2:
                    entries.append((int(value[0]), labels, str(value[1])))
        entries.sort(key=lambda e: e[0])  # streams arrive one after another; merge by time
        return entries

    def read(self) -> tuple[list[Any], int]:
        lines: list[str] = []
        start, seen = self.start_ns, set()  # entries already read at the instant ``start``
        with httpx.Client(
            base_url=self.url,
            headers=self.headers,
            timeout=60,
            trust_env=False,
            transport=self.transport,
        ) as client:
            while start < self.end_ns and len(lines) <= self.max_events:
                entries = self._page(client, start)
                new = [e for e in entries if e not in seen]
                lines.extend(line for _, _, line in new)
                if len(entries) < self.page:
                    break  # the range is exhausted
                last = entries[-1][0]
                if last != start:
                    start, seen = last, {e for e in entries if e[0] == last}
                elif new:
                    seen |= set(new)
                else:
                    start, seen = start + 1, set()  # a full page of one instant, nothing new
        if len(lines) > self.max_events:
            raise LokiError(f"more than {self.max_events} log lines: narrow the range")
        return read_jsonl(lines)
