"""CLI & HTTP Server entry point:
- HTTP Server: python -m collector (activated when PORT env var is set or --server passed)
- CLI Snapshot: python -m collector --source bazaar [--sink local|gcs]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from collector.core import collect_once, utc_now
from collector.fanout import (
    DEFAULT_LOOKAHEAD_MINUTES,
    DEFAULT_OFFSETS,
    DEFAULT_PHASE_SECONDS,
    SCHEDULE_HEADER,
    TaskFanout,
    grid_publication,
    needs_retry,
    parse_offsets,
)
from collector.fetch import Fetcher, HttpFetcher
from collector.sinks import GcsSink, LocalSink, Sink
from collector.sources import SOURCES


class CollectorHTTPServer(ThreadingHTTPServer):
    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        fetcher: Fetcher,
        sink: Sink,
        default_source: str = "bazaar",
        fanout: TaskFanout | None = None,
        log_sink: Sink | None = None,
    ) -> None:
        super().__init__(server_address, RequestHandlerClass)
        self.fetcher = fetcher
        self.sink = sink
        self.default_source = default_source
        self.fanout = fanout
        self.log_sink = log_sink
        # A lastUpdated this instance has fetched, per source, which places Hypixel's
        # publication grid for the fan-out (grid_publication). An instance that has fetched
        # nothing yet leaves the fan-out on its fixed phase.
        self.last_published_ms: dict[str, int] = {}


class CollectorHandler(BaseHTTPRequestHandler):
    server: CollectorHTTPServer

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/healthz", "/health"):
            self._send_json(200, {"status": "ok"})
            return
        if parsed.path == "/collect":
            self._handle_collect(parsed)
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/collect"):
            self._handle_collect(parsed)
            return
        if parsed.path == "/enqueue":
            self._handle_enqueue(parsed)
            return
        self._send_json(404, {"error": "not found"})

    def _resolve_source(self, parsed) -> str | None:
        params = parse_qs(parsed.query)
        source_name = params.get("source", [self.server.default_source])[0]
        if source_name not in SOURCES:
            self._send_json(400, {"error": f"unknown source {source_name!r}; choose from {sorted(SOURCES)}"})
            return None
        return source_name

    def _handle_collect(self, parsed) -> None:
        started_ms = round(utc_now().timestamp() * 1000)
        raw_schedule = self.headers.get(SCHEDULE_HEADER, "")
        scheduled_ms = (
            int(raw_schedule) if len(raw_schedule) == 13 and raw_schedule.isascii() and raw_schedule.isdigit() else None
        )
        source_name = self._resolve_source(parsed)
        if source_name is None:
            return
        raw_attempt = parse_qs(parsed.query).get("attempt", ["0"])[0]
        if not raw_attempt.isdigit():
            self._send_json(400, {"error": f"attempt must be a whole number: {raw_attempt!r}"})
            return
        attempt = int(raw_attempt)

        try:
            record = collect_once(
                SOURCES[source_name], self.server.fetcher, self.server.sink, self.server.log_sink,
                attempt=attempt, scheduled_at_ms=scheduled_ms, handler_started_ms=started_ms,
            )
        except Exception as exc:  # a defect, not a bad day: answer with it rather than dropping the socket
            self._send_json(500, {"source": source_name, "error": repr(exc)})
            return

        if record.last_updated_ms is not None:
            self.server.last_published_ms[source_name] = grid_publication(
                self.server.last_published_ms.get(source_name),
                record.last_updated_ms,
                SOURCES[source_name].publication_period_ms,
            )

        response = {
            "source": record.source,
            "outcome": record.outcome,
            "last_updated_ms": record.last_updated_ms,
            "item_count": record.item_count,
            "object_key": record.object_key,
            "error": record.error,
        }
        if self.server.fanout is not None and needs_retry(record, SOURCES[source_name], attempt):
            try:
                response["retry_scheduled"] = self.server.fanout.schedule_retry(
                    source_name, record.last_updated_ms, attempt + 1, utc_now()
                )
            except Exception as exc:  # the fetch itself succeeded, so it is still reported as one
                response["retry_error"] = repr(exc)
                sys.stderr.write(f"retry not scheduled after a stale {source_name} fetch: {exc!r}\n")

        # Cloud Tasks retries any status but 2xx, so only a failure of our own answers 500.
        self._send_json(200 if record.outcome.ok or record.outcome.source_failed else 500, response)

    def _handle_enqueue(self, parsed) -> None:
        source_name = self._resolve_source(parsed)
        if source_name is None:
            return
        if self.server.fanout is None:
            self._send_json(503, {"error": "fan-out is not configured; set TASKS_QUEUE"})
            return

        try:
            enqueued = self.server.fanout.schedule(
                source_name, utc_now(), self.server.last_published_ms.get(source_name)
            )
        except Exception as exc:  # the scheduler sees a failed tick instead of a silent gap
            self._send_json(500, {"source": source_name, "error": repr(exc)})
            return
        self._send_json(200, {"source": source_name, "enqueued": enqueued})

    def _send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def make_sink(sink_type: str, bucket: str | None, local_root: str) -> Sink:
    if sink_type == "gcs":
        if not bucket:
            raise ValueError("--bucket or GCS_BUCKET is required with --sink gcs")
        return GcsSink(bucket)
    elif sink_type == "local":
        return LocalSink(local_root)
    raise ValueError(f"unknown sink {sink_type!r}; choose 'local' or 'gcs'")


def make_fanout() -> TaskFanout | None:
    """Build the Cloud Tasks fan-out from the environment, or None when it is not configured."""
    queue = os.environ.get("TASKS_QUEUE")
    if not queue:
        return None
    missing = [
        name
        for name in ("TASKS_PROJECT", "TASKS_LOCATION", "TASKS_OIDC_SA", "COLLECT_URL")
        if not os.environ.get(name)
    ]
    if missing:
        raise ValueError(f"TASKS_QUEUE is set but {', '.join(missing)} {'are' if len(missing) > 1 else 'is'} not")
    raw_offsets = os.environ.get("FANOUT_OFFSETS")
    return TaskFanout(
        project=os.environ["TASKS_PROJECT"],
        location=os.environ["TASKS_LOCATION"],
        queue=queue,
        collect_url=os.environ["COLLECT_URL"],
        oidc_email=os.environ["TASKS_OIDC_SA"],
        offsets_seconds=parse_offsets(raw_offsets) if raw_offsets else DEFAULT_OFFSETS,
        lookahead_minutes=_whole_number("FANOUT_LOOKAHEAD_MINUTES", DEFAULT_LOOKAHEAD_MINUTES),
        phase_seconds=_whole_number("FANOUT_PHASE_SECONDS", DEFAULT_PHASE_SECONDS),
    )


def _whole_number(name: str, default: int) -> int:
    """An unset variable takes the default. A malformed one stops startup rather than
    quietly falling back to it."""
    raw = os.environ.get(name)
    if not raw:
        return default
    if not raw.isdigit():
        raise ValueError(f"{name} must be a whole number: {raw!r}")
    return int(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="collector", description="Snapshot Hypixel endpoints into the lake.")
    parser.add_argument("--source", default=os.environ.get("SOURCE", "bazaar"))
    parser.add_argument(
        "--sink", default=os.environ.get("SINK"), help="local or gcs; local unless serving, where it is required"
    )
    parser.add_argument("--bucket", default=os.environ.get("GCS_BUCKET"))
    parser.add_argument("--local-root", default=os.environ.get("LOCAL_ROOT", "data"))
    parser.add_argument(
        "--server", action="store_true", default=bool(os.environ.get("PORT")), help="Run as HTTP server"
    )
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")), help="HTTP server port")
    parser.add_argument("--host", default="0.0.0.0", help="HTTP server host")
    args = parser.parse_args(argv)

    user_agent = os.environ.get("USER_AGENT")
    if not user_agent:
        parser.error("set USER_AGENT to identify yourself, e.g. 'bazaar-pipeline/0.1 (+https://github.com/you/repo)'")

    if args.source not in SOURCES:
        parser.error(f"unknown source {args.source!r}; choose from {sorted(SOURCES)}")

    # On Cloud Run the local sink is the container's in-memory disk, so a deploy that lost
    # SINK would report every snapshot stored while keeping none of them.
    if args.server and not args.sink:
        parser.error("set SINK or --sink explicitly in server mode")

    try:
        sink = make_sink(args.sink or "local", args.bucket, args.local_root)
    except ValueError as err:
        parser.error(str(err))

    fetcher = HttpFetcher(user_agent)
    # Local runs keep a fetch-log file per run because there is nothing else collecting them.
    # In the cloud the structured stdout line is routed to BigQuery, so writing an object per
    # run would duplicate it at the cost of two extra round trips and ~130k objects a month.
    log_sink = sink if isinstance(sink, LocalSink) else None

    if args.server:
        try:
            fanout = make_fanout()
        except ValueError as err:
            parser.error(str(err))
        server = CollectorHTTPServer(
            (args.host, args.port), CollectorHandler, fetcher, sink, args.source, fanout, log_sink
        )
        sys.stderr.write(
            f"Starting collector HTTP server on {args.host}:{args.port} "
            f"(source: {args.source}, sink: {args.sink}, fan-out: {'on' if fanout else 'off'})...\n"
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.shutdown()
        return 0

    record = collect_once(SOURCES[args.source], fetcher, sink, log_sink)
    return 0 if record.outcome.ok else 1


if __name__ == "__main__":
    sys.exit(main())
