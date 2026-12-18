"""OTLPExporter: retry classification, backoff, persistent spool and stats."""

import json
import stat

import httpx
import pytest

from llm_observatory.exporters.otlp import OTLPExporter, backoff_delay


def _exporter(handler, tmp_path=None, **kw):
    ex = OTLPExporter(
        endpoint="http://backend.test",
        spool_dir=tmp_path,
        sleep=lambda s: ex_sleeps.append(s),
        **kw,
    )
    ex._client = httpx.Client(transport=httpx.MockTransport(handler))
    return ex


ex_sleeps: list[float] = []


@pytest.fixture(autouse=True)
def _reset_sleeps():
    ex_sleeps.clear()


def _spans(n=2, prefix="s"):
    return [{"id": f"{prefix}{i}", "trace_id": "t"} for i in range(n)]


def test_backoff_grows_is_jittered_capped_and_honours_retry_after():
    for attempt, ceiling in ((0, 0.5), (1, 1.0), (2, 2.0), (10, 10.0)):
        d = backoff_delay(attempt, 0.5, 10.0)
        assert ceiling / 2 <= d <= ceiling
    assert backoff_delay(0, 0.5, 10.0, retry_after=7.0) >= 7.0
    assert backoff_delay(0, 0.5, 10.0, retry_after=999.0) == 10.0  # capped


def test_transient_failures_are_retried_with_waits_and_then_succeed():
    calls = iter([503, 429, 200])
    ex = _exporter(lambda r: httpx.Response(next(calls)))
    ex.export(_spans(3))
    stats = ex.stats()
    assert stats["exported"] == 3 and stats["retried"] == 2 and stats["dropped"] == 0
    assert len(ex_sleeps) == 2 and ex_sleeps[1] >= ex_sleeps[0] / 2


def test_a_permanent_4xx_is_not_retried_and_counts_as_rejected():
    seen = []
    ex = _exporter(lambda r: seen.append(1) or httpx.Response(422))
    ex.export(_spans())
    assert len(seen) == 1 and ex_sleeps == []
    assert ex.stats()["rejected"] == 2 and ex.stats()["exported"] == 0


def test_without_a_spool_an_exhausted_batch_is_dropped_and_counted():
    ex = _exporter(lambda r: httpx.Response(500), max_retries=3)
    ex.export(_spans(4))
    stats = ex.stats()
    assert stats["dropped"] == 4 and stats["pending"] == 0 and stats["retried"] == 2


def test_spool_keeps_failed_batches_and_recovers_them_in_order(tmp_path):
    up = {"value": False}
    sent: list[list[str]] = []

    def handler(request):
        if not up["value"]:
            return httpx.Response(503)
        sent.append([s["id"] for s in json.loads(request.content)["spans"]])
        return httpx.Response(200)

    ex = _exporter(handler, tmp_path, max_retries=2)
    ex.export(_spans(2, "a"))
    ex.export(_spans(1, "b"))
    stats = ex.stats()
    assert stats["spooled"] == 3 and stats["pending"] == 3 and stats["dropped"] == 0
    files = sorted(tmp_path.glob("batch-*.json"))
    assert len(files) == 2 and stat.S_IMODE(files[0].stat().st_mode) == 0o600

    up["value"] = True  # the backend is back: the next export drains the spool, oldest first
    ex.export(_spans(1, "c"))
    assert sent == [["c0"], ["a0", "a1"], ["b0"]]
    stats = ex.stats()
    assert stats["recovered"] == 3 and stats["pending"] == 0 and not list(tmp_path.glob("*.json"))


def test_the_spool_survives_a_restart(tmp_path):
    down = _exporter(lambda r: httpx.Response(503), tmp_path, max_retries=1)
    down.export(_spans(2))
    assert down.stats()["pending"] == 2
    sent = []
    fresh = _exporter(lambda r: sent.append(r) or httpx.Response(200), tmp_path)
    assert fresh.stats()["pending"] == 2  # a new process sees the old batch
    fresh.flush()  # flushing (e.g. on shutdown) tries the spool
    assert len(sent) == 1 and fresh.stats()["recovered"] == 2


def test_a_permanently_rejected_spooled_batch_is_discarded_not_retried_forever(tmp_path):
    down = _exporter(lambda r: httpx.Response(503), tmp_path, max_retries=1)
    down.export(_spans(1))
    fresh = _exporter(lambda r: httpx.Response(400), tmp_path)
    fresh.flush()
    assert fresh.stats()["rejected"] == 1 and fresh.stats()["pending"] == 0


def test_the_spool_is_bounded_and_evicts_the_oldest(tmp_path):
    ex = _exporter(lambda r: httpx.Response(503), tmp_path, max_retries=1, spool_max_bytes=250)
    for i in range(6):
        ex.export([{"id": f"x{i}", "trace_id": "t", "pad": "p" * 60}])
    stats = ex.stats()
    assert stats["spool_evicted"] >= 1 and stats["pending"] >= 1
    kept = [json.loads(p.read_text())[0]["id"] for p in sorted(tmp_path.glob("batch-*.json"))]
    assert kept[-1] == "x5"  # the newest survives
    assert sum(p.stat().st_size for p in tmp_path.glob("*.json")) <= 250 + 150


def test_network_errors_are_retried_too():
    attempts = []

    def handler(request):
        attempts.append(1)
        if len(attempts) < 3:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200)

    ex = _exporter(handler, max_retries=3)
    ex.export(_spans())
    assert ex.stats()["exported"] == 2 and len(attempts) == 3


def _age(tmp_path, seconds):
    """Rename every spooled batch as if it had been written ``seconds`` ago."""
    import time

    for path in tmp_path.glob("batch-*.json"):
        _, _, rest = path.name.split("-", 2)
        path.rename(path.with_name(f"batch-{time.time_ns() - int(seconds * 1e9):020d}-{rest}"))


def test_a_batch_older_than_the_maximum_age_is_deleted_unsent_and_counted(tmp_path):
    down = _exporter(lambda r: httpx.Response(503), tmp_path, max_retries=1)
    down.export(_spans(2, "old"))
    _age(tmp_path, 3 * 3600)
    down.export(_spans(1, "new"))
    sent: list[list[str]] = []
    fresh = _exporter(
        lambda r: (
            sent.append([s["id"] for s in json.loads(r.content)["spans"]]) or httpx.Response(200)
        ),
        tmp_path,
        spool_max_age_seconds=3600,
    )
    stats = fresh.stats()
    assert stats["spool_expired"] == 2 and stats["pending"] == 1
    fresh.flush()
    assert sent == [["new0"]]  # the old batch never reached the backend
    assert fresh.stats()["recovered"] == 1 and not list(tmp_path.glob("*.json"))


def test_without_a_maximum_age_old_batches_are_kept_as_before(tmp_path):
    down = _exporter(lambda r: httpx.Response(503), tmp_path, max_retries=1)
    down.export(_spans(2))
    _age(tmp_path, 30 * 86400)
    fresh = _exporter(lambda r: httpx.Response(200), tmp_path)
    assert fresh.stats()["spool_expired"] == 0 and fresh.stats()["pending"] == 2
    fresh.flush()
    assert fresh.stats()["recovered"] == 2


def test_a_file_whose_name_carries_no_time_is_not_expired(tmp_path):
    (tmp_path / "batch-manual-copy.json").write_text(json.dumps(_spans(1)))
    ex = _exporter(lambda r: httpx.Response(503), tmp_path, spool_max_age_seconds=1)
    assert ex.stats()["spool_expired"] == 0 and ex.stats()["pending"] == 1


def test_a_maximum_age_must_be_positive():
    with pytest.raises(ValueError):
        OTLPExporter(spool_max_age_seconds=0)


def test_send_report_posts_the_counters_and_when_they_started(tmp_path):
    seen = []

    def handler(request):
        if request.url.path == "/v1/ingest/sender-report":
            seen.append((json.loads(request.content), request.headers.get("authorization")))
            return httpx.Response(200, json={"stored": True})
        return httpx.Response(503)

    ex = _exporter(handler, tmp_path, max_retries=1, api_key="k")
    ex.export(_spans(3))
    assert ex.send_report("proj", "worker-1") is True
    ((body, auth),) = seen
    assert auth == "Bearer k"
    assert (body["project_id"], body["service_instance_id"]) == ("proj", "worker-1")
    assert body["started_at"] == ex.started_at.isoformat()
    assert body["counters"]["spooled"] == 3 and body["counters"]["pending"] == 3


def test_a_report_that_cannot_be_sent_returns_false_and_raises_nothing():
    def down(request):
        raise httpx.ConnectError("refused")

    assert _exporter(down).send_report("proj") is False
    assert _exporter(lambda r: httpx.Response(422)).send_report("proj") is False


def test_a_batch_expired_by_two_callers_at_once_is_counted_once(tmp_path, monkeypatch):
    """Codex review of #132: two callers could both read an old batch before either deleted it,
    and both counted it. Here the second caller runs while the first is reading the batch."""
    import llm_observatory.exporters.otlp as otlp

    first = _exporter(lambda r: httpx.Response(503), tmp_path, max_retries=1)
    first.export(_spans(2))
    _age(tmp_path, 7200)
    first.spool_max_age_seconds = 3600
    second = _exporter(lambda r: httpx.Response(503), tmp_path, spool_max_age_seconds=3600)

    real_loads, inside = otlp.json.loads, []

    def loads(text, *a, **kw):
        if not inside:
            inside.append(True)
            second._expire()  # the other caller, while the first holds the batch's content
        return real_loads(text, *a, **kw)

    monkeypatch.setattr(otlp.json, "loads", loads)
    first._expire()
    monkeypatch.setattr(otlp.json, "loads", real_loads)
    assert first._stats["spool_expired"] + second._stats["spool_expired"] == 2
    assert list(tmp_path.iterdir()) == []


def test_a_batch_that_expires_while_an_earlier_one_is_sent_is_not_sent(tmp_path, monkeypatch):
    """Codex review of #132: the age was checked once before the drain loop, so a slow request
    for the first batch let the second leave the spool past the maximum age. Here the first
    send takes 8 s on a controlled clock; the second batch is 5 s old at the start, 13 s later."""
    import llm_observatory.exporters.otlp as otlp

    down = _exporter(lambda r: httpx.Response(503), tmp_path, max_retries=1)
    down.export(_spans(2, "a"))
    down.export(_spans(2, "b"))
    _age(tmp_path, 5)
    clock = [0.0]
    real_time_ns = otlp.time.time_ns
    monkeypatch.setattr(otlp.time, "time_ns", lambda: real_time_ns() + int(clock[0] * 1e9))

    sent: list[list[str]] = []

    def handler(request):
        sent.append([s["id"] for s in json.loads(request.content)["spans"]])
        clock[0] += 8  # the request takes 8 s
        return httpx.Response(200)

    fresh = _exporter(handler, tmp_path, spool_max_age_seconds=10)
    fresh.flush()
    assert len(sent) == 1, sent  # the second batch was expired, not sent
    stats = fresh.stats()
    assert stats["recovered"] == 2 and stats["spool_expired"] == 2
    assert list(tmp_path.glob("*.json")) == []
