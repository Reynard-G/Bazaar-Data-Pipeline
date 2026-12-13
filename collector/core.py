"""One run fetches one snapshot and records exactly what happened.

Every run, whatever the outcome, ends with exactly one fetch-log record. Completeness
and freshness are then measured from data instead of guessed.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from enum import StrEnum
from typing import Callable

from collector.fetch import Fetcher, FetchError
from collector.sinks import Sink
from collector.sources import Source


class Outcome(StrEnum):
    STORED = "stored"
    DUPLICATE = "duplicate"
    QUARANTINED = "quarantined"
    HTTP_ERROR = "http_error"
    NETWORK_ERROR = "network_error"
    SINK_ERROR = "sink_error"

    @property
    def ok(self) -> bool:
        """The collector did its job. Anything else exits non-zero from the CLI, and every
        failure is an ERROR line in the fetch log, which the alerts count."""
        return self in (Outcome.STORED, Outcome.DUPLICATE, Outcome.QUARANTINED)

    @property
    def source_failed(self) -> bool:
        """Hypixel could not be reached or answered an error. Fetching the same book again
        within seconds rarely helps during an outage and only adds load."""
        return self in (Outcome.HTTP_ERROR, Outcome.NETWORK_ERROR)

    @property
    def severity(self) -> str:
        if self is Outcome.QUARANTINED:
            return "WARNING"
        return "INFO" if self.ok else "ERROR"


@dataclass(frozen=True)
class FetchRecord:
    source: str
    run_id: str
    fetched_at: str  # ISO-8601 UTC: when the response (or the error) came back
    outcome: Outcome
    http_status: int | None = None
    latency_ms: int | None = None
    payload_bytes: int | None = None
    sha256: str | None = None  # of the raw body: reveals identical content under a new timestamp
    last_updated_ms: int | None = None
    source_lag_ms: int | None = None  # fetched_at minus lastUpdated: how stale the cached copy was
    item_count: int | None = None
    cache_control: str | None = None  # kept so a caching-policy change is visible in the data
    object_key: str | None = None
    error: str | None = None
    attempt: int = 0  # 0 for a scheduled fetch, then 1, 2 for retries after a stale book
    scheduled_at_ms: int | None = None
    handler_started_ms: int | None = None
    schedule_lag_ms: int | None = None  # Includes delivery, startup and any queue retries.


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def bronze_key(source: str, last_updated_ms: int) -> str:
    """Partition by the source's own timestamp, never by when the fetch happened.

    One snapshot must always map to one key. Partitioning by fetch time would put the same
    snapshot in two places when polls straddle a boundary (23:59:59 and 00:00:05).
    """
    ts = datetime.fromtimestamp(last_updated_ms / 1000, tz=timezone.utc)
    return f"bronze/{source}/dt={ts:%Y-%m-%d}/hr={ts:%H}/{last_updated_ms}.json.gz"


def quarantine_key(source: str, fetched_at: datetime, run_id: str) -> str:
    # No trustworthy lastUpdated exists for a bad payload, so fetch time is all there is.
    return f"quarantine/{source}/dt={fetched_at:%Y-%m-%d}/{fetched_at:%Y%m%dT%H%M%SZ}_{run_id}.body.gz"


def fetch_log_key(source: str, fetched_at: datetime, run_id: str) -> str:
    # The log describes the act of fetching, so fetch time is the right partition here.
    return f"ops/fetch_log/{source}/dt={fetched_at:%Y-%m-%d}/{fetched_at:%Y%m%dT%H%M%SZ}_{run_id}.json"


def parse_envelope(body: bytes, count_field: str) -> tuple[int, int]:
    """Check only what the collector needs. Deep validation belongs to the silver layer.

    Returns (lastUpdated as epoch milliseconds, number of entries in count_field).
    Raises ValueError for anything that shouldn't go into bronze.
    """
    try:
        doc = json.loads(body)
    except ValueError as exc:  # covers JSONDecodeError and UnicodeDecodeError
        raise ValueError(f"body is not JSON: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("success") is not True:
        raise ValueError("success flag is not true")
    last_updated = doc.get("lastUpdated")
    if type(last_updated) is not int or last_updated <= 0:  # type() check also rejects bools
        raise ValueError(f"lastUpdated is not a positive integer: {last_updated!r}")
    # Current Hypixel timestamps have 13 digits in milliseconds. Reject
    # seconds and microseconds before constructing a date or advancing the grid.
    if not 10**12 <= last_updated < 10**13:
        raise ValueError(f"lastUpdated must be epoch milliseconds: {last_updated!r}")
    entries = doc.get(count_field)
    if not isinstance(entries, (dict, list)) or not entries:
        raise ValueError(f"{count_field!r} is missing or empty")
    return last_updated, len(entries)


def emit_json(record: FetchRecord) -> None:
    """One structured line per run. Cloud Logging reads `severity` and `message` automatically."""
    payload = asdict(record)
    payload["severity"] = record.outcome.severity
    payload["message"] = f"{record.source}: {record.outcome}"
    print(json.dumps(payload, separators=(",", ":")), file=sys.stdout, flush=True)


def collect_once(
    source: Source,
    fetcher: Fetcher,
    sink: Sink,
    log_sink: Sink | None = None,
    now: Callable[[], datetime] = utc_now,
    emit: Callable[[FetchRecord], None] = emit_json,
    attempt: int = 0,
    scheduled_at_ms: int | None = None,
    handler_started_ms: int | None = None,
) -> FetchRecord:
    base = dict(
        source=source.name,
        run_id=uuid.uuid4().hex[:12],
        attempt=attempt,
        scheduled_at_ms=scheduled_at_ms,
        handler_started_ms=handler_started_ms,
        schedule_lag_ms=(
            handler_started_ms - scheduled_at_ms
            if scheduled_at_ms is not None and handler_started_ms is not None else None
        ),
    )

    try:
        result = fetcher.get(source.url)
    except FetchError as exc:
        fetched_at = now()
        record = FetchRecord(
            **base, fetched_at=fetched_at.isoformat(), outcome=Outcome.NETWORK_ERROR, error=str(exc)
        )
        return _finish(record, fetched_at, log_sink, emit)

    fetched_at = now()
    base.update(
        fetched_at=fetched_at.isoformat(),
        http_status=result.status,
        latency_ms=result.latency_ms,
        payload_bytes=len(result.body),
        sha256=hashlib.sha256(result.body).hexdigest(),
        cache_control=result.cache_control,
    )

    if result.status != 200:
        record = FetchRecord(**base, outcome=Outcome.HTTP_ERROR, error=_snippet(result.body))
        return _finish(record, fetched_at, log_sink, emit)

    # Store the exact bytes Hypixel sent, never re-serialized JSON. mtime=0 makes
    # compression deterministic: identical payloads become identical stored bytes.
    compressed = gzip.compress(result.body, mtime=0)

    try:
        last_updated, count = parse_envelope(result.body, source.count_field)
    except ValueError as exc:
        # Bad payloads are kept for inspection but never enter bronze.
        key = quarantine_key(source.name, fetched_at, base["run_id"])
        outcome, error = Outcome.QUARANTINED, str(exc)
        try:
            sink.write_if_absent(key, compressed, "application/gzip")
        except Exception as sink_exc:  # run boundary: record the failure instead of crashing
            outcome, error = Outcome.SINK_ERROR, f"{error}; quarantine write failed: {sink_exc!r}"
        record = FetchRecord(**base, outcome=outcome, object_key=key, error=error)
        return _finish(record, fetched_at, log_sink, emit)

    key = bronze_key(source.name, last_updated)
    snapshot = dict(
        last_updated_ms=last_updated,
        source_lag_ms=round(fetched_at.timestamp() * 1000) - last_updated,
        item_count=count,
        object_key=key,
    )
    try:
        created = sink.write_if_absent(key, compressed, "application/gzip")
    except Exception as exc:  # run boundary: record the failure instead of crashing
        record = FetchRecord(**base, **snapshot, outcome=Outcome.SINK_ERROR, error=repr(exc))
        return _finish(record, fetched_at, log_sink, emit)

    outcome = Outcome.STORED if created else Outcome.DUPLICATE
    record = FetchRecord(**base, **snapshot, outcome=outcome)
    return _finish(record, fetched_at, log_sink, emit)


def _finish(
    record: FetchRecord,
    fetched_at: datetime,
    log_sink: Sink | None,
    emit: Callable[[FetchRecord], None],
) -> FetchRecord:
    """Close out the run with exactly one fetch-log record.

    The record always goes to stdout. It is additionally written as an object only when a
    log_sink is supplied, which local runs do; in the cloud the stdout line is routed to
    BigQuery instead, so an object per run would duplicate it for two extra round trips.
    """
    if log_sink is not None:
        try:
            log_sink.write_if_absent(
                fetch_log_key(record.source, fetched_at, record.run_id),
                json.dumps(asdict(record), separators=(",", ":")).encode(),
                "application/json",
            )
        except Exception as exc:  # the stdout line below still captures the run
            note = f"fetch log write failed: {exc!r}"
            error = f"{record.error}; {note}" if record.error else note
            record = replace(record, outcome=Outcome.SINK_ERROR, error=error)
    emit(record)
    return record


def _snippet(body: bytes, limit: int = 200) -> str:
    return body[:limit].decode("utf-8", errors="replace")
