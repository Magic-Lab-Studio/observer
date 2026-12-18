"""Step 11, second source: a Grafana Loki range query whose log lines are JSON events.

The fake below answers ``GET /loki/api/v1/query_range`` the way Loki does: start inclusive, end
exclusive, at most ``limit`` entries, ``direction=forward``, one ``values`` list per stream. The
live check against a real Loki in a container is in the PR that added this file."""

import json

import httpx
import pytest
from httpx import ASGITransport
from test_event_ingest import MAPPING, T, _events

from app.event_mapping import load_mapping, trace_uuid
from app.main import app
from app.ops import event_ingest as cli

NS = 1_000_000_000


class FakeLoki:
    def __init__(self, entries, *, status=200, result_type="streams"):
        # entries: (ns, line, stream labels)
        self.entries = sorted(entries, key=lambda e: e[0])
        self.status, self.result_type = status, result_type
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert len(self.requests) <= 50, "the reader keeps asking for the same page"
        if self.status != 200:
            return httpx.Response(self.status, text="parse error : bad query")
        q = request.url.params
        assert request.url.path == "/loki/api/v1/query_range" and q["direction"] == "forward"
        start, end, limit = int(q["start"]), int(q["end"]), int(q["limit"])
        picked = [e for e in self.entries if start <= e[0] < end][:limit]
        streams: dict[str, list] = {}
        for ns, line, labels in picked:
            streams.setdefault(labels, []).append([str(ns), line])
        result = [{"stream": {"app": labels}, "values": v} for labels, v in streams.items()]
        return httpx.Response(
            200,
            json={"status": "success", "data": {"resultType": self.result_type, "result": result}},
        )


def _loki_entries(events, labels=("agent",)):
    out = []
    for i, event in enumerate(events):
        ts = event["ts"] if isinstance(event.get("ts"), float) else T
        out.append((int(ts * NS), json.dumps(event), labels[i % len(labels)]))
    return out


def _read(fake, *, page=3, start=T - 10, end=T + 10, **kw):
    source = cli.LokiSource(
        "http://loki:3100",
        '{app="agent"}',
        int(start * NS),
        int(end * NS),
        page=page,
        transport=httpx.MockTransport(fake),
        **kw,
    )
    return source.read()


def test_pages_are_read_forward_once_each_even_across_a_shared_instant():
    events = [{"event": f"e{i}", "ts": T + (i // 2)} for i in range(9)]  # pairs share a second
    fake = FakeLoki(_loki_entries(events, labels=("a", "b")) + [(int(T * NS) + 5, "{broken", "a")])
    got, bad = _read(fake, page=3)
    assert [e["event"] for e in got] == [f"e{i}" for i in range(9)]
    assert bad == 1
    assert len(fake.requests) > 3  # it really paged


def test_a_full_page_of_one_instant_ends_instead_of_looping():
    same = [(int(T * NS), json.dumps({"event": f"e{i}"}), "a") for i in range(5)]
    later = [(int(T * NS) + 1, json.dumps({"event": "after"}), "a")]
    fake = FakeLoki(same + later)
    got, _ = _read(fake, page=3)
    assert got[-1]["event"] == "after" and len(fake.requests) < 10
    # Loki cannot page inside one nanosecond: what did not fit in the page is lost, never repeated.
    assert len({e["event"] for e in got}) == len(got)


def test_loki_errors_and_metric_queries_are_refused_plainly():
    with pytest.raises(cli.LokiError, match="Loki answered 400"):
        _read(FakeLoki([], status=400))
    with pytest.raises(cli.LokiError, match="log query"):
        _read(FakeLoki([], result_type="matrix"))

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(cli.LokiError, match="Loki unreachable"):
        _read(down)
    with pytest.raises(cli.LokiError, match="narrow the range"):
        _read(FakeLoki(_loki_entries([{"event": "x", "ts": T}] * 4)), max_events=2)


def test_token_and_tenant_are_sent_as_headers():
    fake = FakeLoki(_loki_entries(_events()[:1]))
    _read(fake, token="s3cret", tenant="team-a")
    assert fake.requests[0].headers["Authorization"] == "Bearer s3cret"
    assert fake.requests[0].headers["X-Scope-OrgID"] == "team-a"


def _args(tmp_path, *extra):
    (tmp_path / "map.yaml").write_text(MAPPING)
    return ["--mapping", str(tmp_path / "map.yaml"), "--project", "loki", *extra]


def test_cli_dry_run_from_loki_prints_traces_and_never_the_token(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LOKI_TOKEN", "s3cret-token")
    fake = FakeLoki(_loki_entries(_events()[:5]))

    def refuse(request):
        raise AssertionError("dry run must not send")

    code = cli.main(
        _args(
            tmp_path,
            "--loki-url",
            "http://loki:3100",
            "--loki-query",
            '{app="agent"}',
            "--start",
            str(T - 10),
            "--end",
            str(T + 10),
            "--dry-run",
        ),
        transport=httpx.MockTransport(refuse),
        loki_transport=httpx.MockTransport(fake),
    )
    printed = capsys.readouterr().out
    assert code == 0 and "s3cret-token" not in printed
    out = json.loads(printed)
    assert out["traces"][0]["span_names"] == ["cache", "job", "search"]
    assert fake.requests[0].headers["Authorization"] == "Bearer s3cret-token"


@pytest.mark.parametrize(
    "extra",
    [
        ["--loki-url", "http://loki:3100"],  # no query
        ["--loki-url", "http://loki:3100", "--loki-query", '{a="b"}', "--since", "soon"],
        [
            "--loki-url",
            "http://loki:3100",
            "--loki-query",
            '{a="b"}',
            "--since",
            "1h",
            "--start",
            "1",
        ],
        ["--loki-url", "http://loki:3100", "--loki-query", '{a="b"}', "--start", "5", "--end", "5"],
        ["--from", "ev.jsonl", "--since", "1h"],  # Loki option on a file
    ],
)
def test_cli_refuses_inconsistent_loki_options(tmp_path, capsys, extra):
    assert cli.main(_args(tmp_path, *extra)) == 2
    assert "error" in json.loads(capsys.readouterr().out)


def test_since_means_back_from_now(monkeypatch):
    monkeypatch.setattr(cli.time, "time", lambda: 1000.0)
    args = cli.build_parser().parse_args(
        [
            "--mapping",
            "m",
            "--project",
            "p",
            "--loki-url",
            "http://l",
            "--loki-query",
            '{a="b"}',
            "--since",
            "2m",
        ]
    )
    source = cli.source_of(args)
    assert (source.start_ns, source.end_ns) == (880 * NS, 1000 * NS)


@pytest.mark.anyio
async def test_loki_events_are_stored_once_through_the_route(tmp_path, client):
    fake = FakeLoki(_loki_entries(_events()[:5]))
    args = cli.build_parser().parse_args(
        _args(
            tmp_path,
            "--loki-url",
            "http://loki:3100",
            "--loki-query",
            '{app="agent"}',
            "--start",
            str(T - 10),
            "--end",
            str(T + 10),
        )
    )
    events, bad = cli.source_of(args, httpx.MockTransport(fake)).read()
    mapping_text = (tmp_path / "map.yaml").read_text()
    for expected in ((1, 0), (0, 1)):  # a second read of the same range stores nothing new
        report = await cli.send(
            mapping_text,
            load_mapping(mapping_text),
            events,
            url="http://test",
            api_key="",
            project="loki",
            environment="test",
            batch_size=100,
            transport=ASGITransport(app=app),
        )
        assert (report["accepted"], report["duplicates"]) == expected
    spans = (await client.get(f"/v1/traces/{trace_uuid('loki', 'job-1')}/spans")).json()
    assert bad == 0 and len(spans) == 3


def test_the_same_line_at_the_same_instant_in_two_streams_is_read_twice():
    """Codex review of #131: border dedupe keyed on (time, line) dropped the second stream's copy
    when a page ended between them, so the count depended on the page size."""
    lines = [json.dumps({"n": n}) for n in range(4)]
    entries = [
        (int((T - 2) * NS), lines[0], "a"),
        (int((T - 1) * NS), lines[1], "a"),
        (int(T * NS), lines[2], "a"),
        (int(T * NS), lines[2], "b"),  # the same line, same instant, another stream
        (int((T + 1) * NS), lines[3], "b"),
    ]
    for page in (2, 3, 5000):
        events, bad = _read(FakeLoki(entries), page=page)
        assert (len(events), bad) == (5, 0), page
