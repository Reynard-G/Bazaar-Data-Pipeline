import gzip
import json
from datetime import datetime, timezone
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.servers import request, running

from collector.__main__ import CollectorHandler, CollectorHTTPServer, main, make_fanout
from collector.core import FetchRecord, Outcome, collect_once, emit_json
from collector.fetch import DEFAULT_TIMEOUT, FetchError, FetchResult, HttpFetcher
from collector.sinks import LocalSink
from collector.sources import SOURCES

BAZAAR = SOURCES["bazaar"]
# 23:59:59 UTC on Sept 16. The default fetch below happens six seconds later, on Sept 17.
LAST_UPDATED = int(datetime(2026, 9, 16, 23, 59, 59, tzinfo=timezone.utc).timestamp() * 1000)
FETCHED_AT = "2026-09-17T00:00:05+00:00"


def bazaar_body(**overrides) -> bytes:
    doc = {
        "success": True,
        "lastUpdated": LAST_UPDATED,
        "products": {
            "ENCHANTED_DIAMOND": {
                "product_id": "ENCHANTED_DIAMOND",
                "sell_summary": [{"amount": 512, "pricePerUnit": 1310.5, "orders": 3}],
                "buy_summary": [{"amount": 128, "pricePerUnit": 1402.0, "orders": 1}],
                "quick_status": {"productId": "ENCHANTED_DIAMOND", "sellPrice": 1308.1, "buyPrice": 1405.9},
            }
        },
    }
    doc.update(overrides)
    return json.dumps(doc).encode()


class FakeFetcher:
    def __init__(self, response):
        self._response = response

    def get(self, url):
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


class BrokenSink:
    def write_if_absent(self, key, data, content_type):
        raise OSError("disk full")


def response(body: bytes, status: int = 200) -> FetchResult:
    return FetchResult(status=status, body=body, cache_control="public, max-age=60", latency_ms=37)


def collect(
    root: Path, fake, at: str = FETCHED_AT, source=BAZAAR, sink=None, write_log=True
) -> FetchRecord:
    """One run against a fake fetcher. write_log=False matches the cloud, where the fetch
    log goes only to stdout."""
    resolved = sink or LocalSink(root)
    return collect_once(
        source,
        FakeFetcher(fake),
        resolved,
        log_sink=resolved if write_log else None,
        now=lambda: datetime.fromisoformat(at),
        emit=lambda record: None,
    )


def files_under(root: Path, prefix: str) -> list[Path]:
    base = root / prefix
    return sorted(p for p in base.rglob("*") if p.is_file()) if base.exists() else []


def test_snapshot_is_partitioned_by_source_time_not_fetch_time(tmp_path):
    record = collect(tmp_path, response(bazaar_body()))

    assert record.outcome == "stored"
    # Fetched on Sept 17, but the snapshot belongs to Sept 16, hour 23.
    assert record.object_key == f"bronze/bazaar/dt=2026-09-16/hr=23/{LAST_UPDATED}.json.gz"
    assert record.source_lag_ms == 6_000
    assert record.item_count == 1


def test_stored_bytes_are_exactly_what_the_api_sent(tmp_path):
    body = bazaar_body()
    record = collect(tmp_path, response(body))

    assert gzip.decompress((tmp_path / record.object_key).read_bytes()) == body


def test_same_snapshot_twice_is_a_duplicate_and_never_rewritten(tmp_path):
    first = collect(tmp_path, response(bazaar_body()))
    original = (tmp_path / first.object_key).read_bytes()
    second = collect(tmp_path, response(bazaar_body()), at="2026-09-17T00:00:55+00:00")

    assert (first.outcome, second.outcome) == ("stored", "duplicate")
    assert second.object_key == first.object_key
    assert (tmp_path / first.object_key).read_bytes() == original
    assert len(files_under(tmp_path, "bronze")) == 1


def test_compression_is_deterministic(tmp_path):
    a = collect(tmp_path / "a", response(bazaar_body()))
    b = collect(tmp_path / "b", response(bazaar_body()), at="2026-09-17T00:07:00+00:00")

    assert (tmp_path / "a" / a.object_key).read_bytes() == (tmp_path / "b" / b.object_key).read_bytes()


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"<html>502 Bad Gateway</html>", "not JSON"),
        (bazaar_body(success=False), "success"),
        (bazaar_body(lastUpdated=None), "lastUpdated"),
        (bazaar_body(lastUpdated=True), "lastUpdated"),
        (bazaar_body(lastUpdated=LAST_UPDATED // 1000), "lastUpdated"),
        (bazaar_body(lastUpdated=LAST_UPDATED * 1000), "lastUpdated"),
        (bazaar_body(lastUpdated=10**100), "lastUpdated"),
        (bazaar_body(products={}), "products"),
    ],
)
def test_bad_payload_is_quarantined_not_dropped_and_not_in_bronze(tmp_path, body, reason):
    record = collect(tmp_path, response(body))

    assert record.outcome == "quarantined"
    assert reason in record.error
    assert files_under(tmp_path, "bronze") == []
    assert gzip.decompress((tmp_path / record.object_key).read_bytes()) == body


def test_http_error_is_logged_without_writing_data(tmp_path):
    record = collect(tmp_path, response(b"Service Unavailable", status=503))

    assert record.outcome == "http_error"
    assert record.http_status == 503
    assert "Service Unavailable" in record.error
    assert files_under(tmp_path, "bronze") == []
    assert files_under(tmp_path, "quarantine") == []


def test_network_error_is_logged_and_fails_the_run(tmp_path):
    record = collect(tmp_path, FetchError("ConnectTimeout: timed out"))

    assert record.outcome == "network_error"
    assert not record.outcome.ok


def test_sink_failure_fails_the_run():
    record = collect(Path("unused"), response(bazaar_body()), sink=BrokenSink())

    assert record.outcome == "sink_error"
    assert "disk full" in record.error


def test_every_run_writes_exactly_one_fetch_log_record(tmp_path):
    runs = [
        response(bazaar_body()),
        response(bazaar_body()),
        response(b"not json"),
        response(b"", status=500),
        FetchError("boom"),
    ]
    for minute, fake in enumerate(runs):
        collect(tmp_path, fake, at=f"2026-09-17T00:0{minute}:05+00:00")

    outcomes = sorted(json.loads(p.read_text())["outcome"] for p in files_under(tmp_path, "ops/fetch_log"))
    assert outcomes == sorted(["stored", "duplicate", "quarantined", "http_error", "network_error"])


def test_items_source_uses_its_own_prefix_and_count_field(tmp_path):
    body = json.dumps({"success": True, "lastUpdated": LAST_UPDATED, "items": [{"id": "A"}, {"id": "B"}]}).encode()
    record = collect(tmp_path, response(body), source=SOURCES["items"])

    assert record.outcome == "stored"
    assert record.item_count == 2
    assert record.object_key.startswith("bronze/items/dt=2026-09-16/")


def election_body(**overrides) -> bytes:
    doc = {
        "success": True,
        "lastUpdated": LAST_UPDATED,
        "mayor": {"key": "economist", "name": "Diaz", "perks": [{"name": "Volume Trading"}]},
        "current": {"year": 516, "candidates": [{"key": "fishing", "name": "Marina"}]},
    }
    doc.update(overrides)
    return json.dumps(doc).encode()


def test_election_source_uses_its_own_prefix(tmp_path):
    record = collect(tmp_path, response(election_body()), source=SOURCES["election"])

    assert record.outcome == "stored"
    assert record.object_key.startswith("bronze/election/dt=2026-09-16/")


def test_an_election_payload_without_a_mayor_is_quarantined(tmp_path):
    record = collect(tmp_path, response(election_body(mayor={})), source=SOURCES["election"])

    assert record.outcome == "quarantined"
    assert "mayor" in record.error


def test_structured_log_line_carries_severity(capsys):
    emit_json(FetchRecord("bazaar", "abc123", FETCHED_AT, Outcome.QUARANTINED, error="success flag is not true"))
    line = json.loads(capsys.readouterr().out)

    assert line["severity"] == "WARNING"
    assert line["message"] == "bazaar: quarantined"


def test_cli_refuses_to_run_without_user_agent(monkeypatch):
    monkeypatch.delenv("USER_AGENT", raising=False)
    with pytest.raises(SystemExit) as exit_info:
        main(["--sink", "local"])
    assert exit_info.value.code == 2


def test_server_mode_refuses_to_start_without_an_explicit_sink(monkeypatch):
    monkeypatch.setenv("USER_AGENT", "test-agent")
    monkeypatch.delenv("SINK", raising=False)

    with pytest.raises(SystemExit) as exit_info:
        main(["--server", "--port", "0"])

    assert exit_info.value.code == 2


def test_a_malformed_fanout_setting_stops_startup_rather_than_falling_back(monkeypatch):
    # A malformed value used to fall back to the default without a word.
    for name in ("TASKS_QUEUE", "TASKS_PROJECT", "TASKS_LOCATION", "TASKS_OIDC_SA", "COLLECT_URL"):
        monkeypatch.setenv(name, "set")
    monkeypatch.setenv("FANOUT_PHASE_SECONDS", "8s")

    with pytest.raises(ValueError, match="FANOUT_PHASE_SECONDS"):
        make_fanout()


def test_http_server_health_and_collect(tmp_path):
    fetcher = FakeFetcher(response(bazaar_body()))
    server = CollectorHTTPServer(("127.0.0.1", 0), CollectorHandler, fetcher, LocalSink(tmp_path))

    with running(server) as port:
        health = request(port, "GET", "/healthz")
        status, body = request(port, "POST", "/collect")

    assert health == (200, {"status": "ok"})
    assert status == 200
    assert body["outcome"] == "stored"
    assert body["source"] == "bazaar"
    assert "object_key" in body


def test_a_collect_that_raises_answers_500_rather_than_dropping_the_connection(tmp_path):
    """An unexpected failure has to come back as a response, not as a closed socket.

    collect_once wraps every call it makes, so reaching here at all means a defect rather
    than a bad day at Hypixel. Unhandled, it escapes into the server, which closes the
    connection without answering: Cloud Tasks sees a reset rather than a status, and the
    only account of what happened is a stack trace on stderr. The same handling /enqueue
    already has turns that into a failure with a reason attached. The run still writes no
    fetch-log record, because that is collect_once's to write and it never returned.
    """
    fetcher = FakeFetcher(RuntimeError("boom"))
    server = CollectorHTTPServer(("127.0.0.1", 0), CollectorHandler, fetcher, LocalSink(tmp_path))

    with running(server) as port:
        status, body = request(port, "POST", "/collect")

    assert status == 500
    assert body["source"] == "bazaar"
    assert "boom" in body["error"]


@pytest.mark.parametrize(
    ("failures", "status", "body"),
    [(2, 200, b'{"success": true}'), (3, 503, b"Service Unavailable")],
)
def test_http_fetcher_retries_a_503_and_returns_the_last_response(failures, status, body):
    attempts = 0

    class FlakyHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal attempts
            attempts += 1
            if attempts <= failures:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"Service Unavailable")
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"success": true}')

        def log_message(self, format, *args):
            pass

    with running(HTTPServer(("127.0.0.1", 0), FlakyHandler)) as port:
        fetcher = HttpFetcher(user_agent="test-agent", retries=2, backoff_factor=0.0)
        result = fetcher.get(f"http://127.0.0.1:{port}/")

    assert attempts == 3
    assert (result.status, result.body) == (status, body)


def test_http_fetcher_does_not_wait_out_a_retry_after_header():
    """urllib3 honours Retry-After on 429 and 503 for up to six hours. A 503 asking for 30 s
    held the request past Cloud Run's 30 s limit, which ends it as a bare 504 with no
    fetch-log record, so completeness counted a source outage as a collector fault."""
    attempts = 0

    class ThrottlingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal attempts
            attempts += 1
            self.send_response(503)
            self.send_header("Retry-After", "5")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    with running(HTTPServer(("127.0.0.1", 0), ThrottlingHandler)) as port:
        fetcher = HttpFetcher(user_agent="test-agent", retries=2, backoff_factor=0.0)
        started = time.monotonic()
        result = fetcher.get(f"http://127.0.0.1:{port}/")
        elapsed = time.monotonic() - started

    assert (attempts, result.status) == (3, 503)
    assert elapsed < 5


def test_http_fetcher_does_not_retry_a_read_timeout():
    """A hung source is tried once: in an outage the timeout repeats on every retry, and the
    next scheduled fetch, 20 s later, is the real retry. Retrying stacked three timeouts into
    one request, far past Cloud Run's limit."""
    attempts = 0

    class HungHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal attempts
            attempts += 1
            time.sleep(1.0)

        def log_message(self, format, *args):
            pass

    with running(ThreadingHTTPServer(("127.0.0.1", 0), HungHandler)) as port:
        fetcher = HttpFetcher(user_agent="test-agent", timeout=(1.0, 0.2), retries=2, backoff_factor=0.0)
        with pytest.raises(FetchError, match="ReadTimeout"):
            fetcher.get(f"http://127.0.0.1:{port}/")
        time.sleep(0.5)

    assert attempts == 1


@pytest.mark.parametrize(("drops", "expected"), [(1, "200"), (2, "RemoteDisconnected")])
def test_http_fetcher_retries_a_connection_closed_without_a_response_once(drops, expected):
    """From 2026-10-13 Hypixel's edge closed up to 5% of connections without answering. urllib3
    files that with read timeouts, so read=0 stopped it retrying and each one lost a snapshot."""
    attempts = 0

    class DroppingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal attempts
            attempts += 1
            if attempts > drops:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"success": true}')

        def log_message(self, format, *args):
            pass

    with running(HTTPServer(("127.0.0.1", 0), DroppingHandler)) as port:
        fetcher = HttpFetcher(user_agent="test-agent", retries=2, backoff_factor=0.0)
        try:
            outcome = str(fetcher.get(f"http://127.0.0.1:{port}/").status)
        except FetchError as error:
            outcome = str(error)

    assert attempts == 2
    assert expected in outcome


def test_http_fetcher_opens_a_new_connection_for_every_fetch():
    """A pooled connection the edge closes just as the next fetch goes out on it fails at once
    with no response; at one fetch per 20 s, reuse saves only a handshake."""
    connections = 0

    class KeepAliveHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            nonlocal connections
            connections += 1
            super().setup()

        def do_GET(self):
            body = b'{"success": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    with running(ThreadingHTTPServer(("127.0.0.1", 0), KeepAliveHandler)) as port:
        fetcher = HttpFetcher(user_agent="test-agent")
        fetcher.get(f"http://127.0.0.1:{port}/")
        fetcher.get(f"http://127.0.0.1:{port}/")

    assert connections == 2


def test_one_hung_attempt_ends_inside_cloud_runs_request_timeout():
    # Cloud Run ends a collect request at 30 s (RUNBOOK). A fetch that outlives it leaves a
    # bare 504 with no logged reason, which is how 178 requests ended in Hypixel's 2026-09-29
    # outage, and bills the full 30 s.
    connect, read = DEFAULT_TIMEOUT
    assert connect + read < 30


def test_no_fetch_log_object_is_written_when_logging_is_the_system_of_record(tmp_path):
    record = collect(tmp_path, response(bazaar_body()), write_log=False)

    assert record.outcome == "stored"
    assert len(files_under(tmp_path, "bronze")) == 1
    assert files_under(tmp_path, "ops/fetch_log") == []


def test_a_failed_snapshot_write_still_fails_the_run_without_a_log_sink():
    record = collect(Path("unused"), response(bazaar_body()), sink=BrokenSink(), write_log=False)

    assert record.outcome == "sink_error"
    assert not record.outcome.ok


def test_the_attempt_is_recorded_in_the_fetch_log(tmp_path):
    sink = LocalSink(tmp_path)
    record = collect_once(
        BAZAAR,
        FakeFetcher(response(bazaar_body())),
        sink,
        log_sink=sink,
        now=lambda: datetime.fromisoformat(FETCHED_AT),
        emit=lambda record: None,
        attempt=1,
    )

    assert record.attempt == 1
    [log] = files_under(tmp_path, "ops/fetch_log")
    assert json.loads(log.read_text())["attempt"] == 1
