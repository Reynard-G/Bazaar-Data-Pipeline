import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from collector.__main__ import main
from collector.core import OK_OUTCOMES, FetchRecord, collect_once, emit_json
from collector.fetch import FetchError, FetchResult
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


def collect(root: Path, fake, at: str = FETCHED_AT, source=BAZAAR, sink=None) -> FetchRecord:
    resolved = sink or LocalSink(root)
    return collect_once(
        source,
        FakeFetcher(fake),
        resolved,
        log_sink=resolved,
        now=lambda: datetime.fromisoformat(at),
        emit=lambda record: None,
    )


def collect_without_log_sink(fake, sink) -> FetchRecord:
    return collect_once(
        BAZAAR,
        FakeFetcher(fake),
        sink,
        log_sink=None,
        now=lambda: datetime.fromisoformat(FETCHED_AT),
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
    assert record.outcome not in OK_OUTCOMES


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


def test_structured_log_line_carries_severity(capsys):
    emit_json(FetchRecord("bazaar", "abc123", FETCHED_AT, "quarantined", error="success flag is not true"))
    line = json.loads(capsys.readouterr().out)

    assert line["severity"] == "WARNING"
    assert line["message"] == "bazaar: quarantined"


def test_cli_refuses_to_run_without_user_agent(monkeypatch):
    monkeypatch.delenv("USER_AGENT", raising=False)
    with pytest.raises(SystemExit) as exit_info:
        main(["--sink", "local"])
    assert exit_info.value.code == 2


def test_http_server_health_and_collect(tmp_path):
    import threading
    import urllib.request
    from collector.__main__ import CollectorHandler, CollectorHTTPServer

    fetcher = FakeFetcher(response(bazaar_body()))
    sink = LocalSink(tmp_path)
    server = CollectorHTTPServer(("127.0.0.1", 0), CollectorHandler, fetcher, sink, default_source="bazaar")
    port = server.server_address[1]

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # Health check
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz") as res:
            assert res.status == 200
            data = json.loads(res.read().decode())
            assert data["status"] == "ok"

        # Trigger collection via POST
        req = urllib.request.Request(f"http://127.0.0.1:{port}/collect", method="POST")
        with urllib.request.urlopen(req) as res:
            assert res.status == 200
            data = json.loads(res.read().decode())
            assert data["outcome"] == "stored"
            assert data["source"] == "bazaar"
            assert "object_key" in data
    finally:
        server.shutdown()


def test_a_collect_that_raises_answers_500_rather_than_dropping_the_connection(tmp_path):
    """An unexpected failure has to come back as a response, not as a closed socket.

    collect_once wraps every call it makes, so reaching here at all means a defect rather
    than a bad day at Hypixel. Unhandled, it escapes into the server, which closes the
    connection without answering: Cloud Tasks sees a reset rather than a status, and the
    only account of what happened is a stack trace on stderr. The same handling /enqueue
    already has turns that into a failure with a reason attached. The run still writes no
    fetch-log record, because that is collect_once's to write and it never returned.
    """
    import threading
    import urllib.error
    import urllib.request
    from collector.__main__ import CollectorHandler, CollectorHTTPServer

    fetcher = FakeFetcher(RuntimeError("boom"))
    server = CollectorHTTPServer(
        ("127.0.0.1", 0), CollectorHandler, fetcher, LocalSink(tmp_path), default_source="bazaar"
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}/collect", method="POST")
        with pytest.raises(urllib.error.HTTPError) as failure:
            urllib.request.urlopen(request)

        assert failure.value.code == 500
        body = json.loads(failure.value.read().decode())
        assert body["source"] == "bazaar"
        assert "boom" in body["error"]
    finally:
        server.shutdown()


def test_http_fetcher_retries_on_503_and_succeeds():
    import threading
    from http.server import HTTPServer, BaseHTTPRequestHandler
    from collector.fetch import HttpFetcher

    attempts = 0

    class FlakyHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                self.send_response(503)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"Service Unavailable")
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"success": true}')

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), FlakyHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        fetcher = HttpFetcher(user_agent="test-agent", retries=2, backoff_factor=0.0)
        result = fetcher.get(f"http://127.0.0.1:{port}/")
        assert attempts == 3
        assert result.status == 200
        assert result.body == b'{"success": true}'
    finally:
        server.shutdown()


def test_http_fetcher_exhausts_retries():
    import threading
    from http.server import HTTPServer, BaseHTTPRequestHandler
    from collector.fetch import HttpFetcher

    attempts = 0

    class FailingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal attempts
            attempts += 1
            self.send_response(503)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Always Failing")

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), FailingHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        fetcher = HttpFetcher(user_agent="test-agent", retries=2, backoff_factor=0.0)
        result = fetcher.get(f"http://127.0.0.1:{port}/")
        assert attempts == 3
        assert result.status == 503
        assert result.body == b"Always Failing"
    finally:
        server.shutdown()




def test_no_fetch_log_object_is_written_when_logging_is_the_system_of_record(tmp_path):
    record = collect_without_log_sink(response(bazaar_body()), LocalSink(tmp_path))

    assert record.outcome == "stored"
    assert len(files_under(tmp_path, "bronze")) == 1
    assert files_under(tmp_path, "ops/fetch_log") == []


def test_a_failed_snapshot_write_still_fails_the_run_without_a_log_sink():
    record = collect_without_log_sink(response(bazaar_body()), BrokenSink())

    assert record.outcome == "sink_error"
    assert record.outcome not in OK_OUTCOMES
