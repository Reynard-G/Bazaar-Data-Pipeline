"""Sub-minute collection via Cloud Tasks.

Cloud Scheduler cron cannot express intervals shorter than a minute, and sleeping inside a
Cloud Run request bills the container for the wait. Cloud Tasks holds the delay instead:
one scheduler tick enqueues several tasks with staggered schedule_time values, and the
container only wakes for the fetch itself.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import Lock

from collector.core import FetchRecord, Outcome
from collector.sources import SOURCES, Source

SCHEDULE_HEADER = "X-Bazaar-Scheduled-Ms"
DEFAULT_OFFSETS = (0, 20, 40)
DEFAULT_LOOKAHEAD_MINUTES = 1
# Seconds past each offset that lookahead tasks fire when no publication has been seen yet.
# Fetching too soon after Hypixel publishes can return the previous book: at 4, about 0.8%
# of fetches did.
DEFAULT_PHASE_SECONDS = 8

# How long after a publication to fetch. Every Hypixel restart moves its publication grid,
# so the phase follows the accepted grid. Fetches 3 s after a publication were
# served the previous book 1.1% of the time, 5.4 s after 0.22%, 9.4 s after 0.03%; 10 s is
# also as far as possible from the next publication, where fetch jitter can skip a book.
PUBLICATION_MARGIN_MS = 10_000

# A duplicate copy at least one publication old means the fetch arrived before Hypixel
# served the next one, which the next scheduled fetch may already miss. Older than the
# stall bound, Hypixel has stopped publishing and fetching again finds nothing new.
STALLED_AFTER_MS = 60_000
RETRY_DELAY_SECONDS = 4
MAX_RETRIES = 2

# Keep the established phase for ordinary publication jitter. Larger moves
# need two distinct books on the new grid. Normal books in the Dec 11–13
# traces tended to vary by tens of milliseconds, so allow 500 ms of spread.
LATE_PUBLICATION_MS = 3_000
PHASE_AGREEMENT_MS = 500


def needs_retry(record: FetchRecord, source: Source, attempt: int) -> bool:
    return (
        source.publication_period_ms is not None
        and record.outcome is Outcome.DUPLICATE
        and record.source_lag_ms is not None
        and source.publication_period_ms <= record.source_lag_ms < STALLED_AFTER_MS
        and attempt < MAX_RETRIES
    )


def phase_distance(a: int, b: int, period_ms: int) -> int:
    """Shortest distance between two phases, including across the wrap."""
    delta = (a - b) % period_ms
    return min(delta, period_ms - delta)


def grid_publication(
    known_ms: int | None, last_updated_ms: int, period_ms: int | None, *, previous_ms: int | None = None
) -> int:
    """Choose the grid anchor. A lone known book is also the previous observation."""
    if known_ms is None:
        return last_updated_ms
    if previous_ms is None:
        previous_ms = known_ms
    elapsed = last_updated_ms - previous_ms
    if elapsed <= 0:
        return known_ms
    if period_ms is None or elapsed >= STALLED_AFTER_MS:
        # Hypixel restarts typically leave a 72–94 second gap.
        return last_updated_ms
    if previous_ms == known_ms and elapsed < period_ms - PHASE_AGREEMENT_MS:
        # The first reading may itself have been late. Correct it on a
        # shortened interval, but ignore millisecond noise near the wrap.
        return last_updated_ms

    # One delayed book can wrap the next minute's tasks from :16 to
    # :00. On recovery, :40 to :16 then leaves 36 s between fetches.
    if (
        phase_distance(last_updated_ms, known_ms, period_ms) >= LATE_PUBLICATION_MS
        and phase_distance(previous_ms, known_ms, period_ms) >= LATE_PUBLICATION_MS
        and phase_distance(last_updated_ms, previous_ms, period_ms) <= PHASE_AGREEMENT_MS
    ):
        return last_updated_ms
    return known_ms


class PublicationGrid:
    """One source on one instance. Only newer publications can confirm a shift."""

    def __init__(self, period_ms: int | None) -> None:
        self._period = period_ms
        self._anchor: int | None = None
        self._latest: int | None = None
        self._lock = Lock()

    @property
    def anchor_ms(self) -> int | None:
        with self._lock:
            return self._anchor

    def observe(self, published_ms: int) -> None:
        with self._lock:
            if self._latest is not None and published_ms <= self._latest:
                return
            self._anchor = grid_publication(self._anchor, published_ms, self._period, previous_ms=self._latest)
            self._latest = published_ms


class TaskFanout:
    def __init__(
        self,
        project: str,
        location: str,
        queue: str,
        collect_url: str,
        oidc_email: str,
        offsets_seconds: tuple[int, ...] = DEFAULT_OFFSETS,
        client: object | None = None,
        lookahead_minutes: int = DEFAULT_LOOKAHEAD_MINUTES,
        phase_seconds: int = DEFAULT_PHASE_SECONDS,
    ) -> None:
        from google.cloud import tasks_v2  # lazy import: tests and local runs don't need it

        self._client = client or tasks_v2.CloudTasksClient()
        self._parent = self._client.queue_path(project, location, queue)
        self._collect_url = collect_url
        self._oidc_email = oidc_email
        self._offsets = offsets_seconds
        self._lookahead_minutes = lookahead_minutes
        self._phase_seconds = phase_seconds

    def schedule(self, source: str, now: datetime, last_published_ms: int | None = None) -> list[int]:
        """Enqueue collect tasks for the current tick and lookahead ticks.

        Lookahead tasks fire PUBLICATION_MARGIN_MS after the source's publication grid, read
        from last_published_ms, a lastUpdated on the accepted grid. Without one, for a source with no
        fixed grid, or with offsets that are not whole publication periods, they fire
        phase_seconds past each offset.

        Returns the distinct offsets that were newly enqueued.
        """
        # Floored to the minute so a scheduler retry within the same tick reuses the same
        # task names and is deduplicated by Cloud Tasks instead of double-enqueueing.
        current_tick = int(now.timestamp()) // 60 * 60
        enqueued = []
        period_ms = SOURCES[source].publication_period_ms
        follows_grid = period_ms is not None and all(offset * 1000 % period_ms == 0 for offset in self._offsets)
        recovery_window = None
        if last_published_ms is not None and follows_grid:
            phase = timedelta(milliseconds=(last_published_ms + PUBLICATION_MARGIN_MS) % period_ms)
            if self._lookahead_minutes:
                recovery_window = timedelta(milliseconds=period_ms - PUBLICATION_MARGIN_MS)
        else:
            phase = timedelta(seconds=self._phase_seconds)

        for minute_offset in range(self._lookahead_minutes + 1):
            tick = current_tick + minute_offset * 60
            tick_base = datetime.fromtimestamp(tick, tz=now.tzinfo or timezone.utc)

            # Upcoming minutes anchor to the phase above, never to this tick's arrival time.
            # Deriving the phase from arrival would let consecutive minutes drift apart by
            # more than the offset spacing and lose an update, which is the failure the
            # lookahead exists to prevent.
            for offset in self._offsets:
                task_name = f"{self._parent}/tasks/{source}-{tick}-{offset}"

                schedule_time = tick_base + timedelta(seconds=offset) + phase
                if minute_offset == 0:
                    if recovery_window is None:
                        schedule_time = now + timedelta(seconds=offset)
                    elif now >= schedule_time + recovery_window:
                        # The next publication is already due. Do not dispatch
                        # a burst of expired slots after a missing tick.
                        continue
                    else:
                        # The previous tick normally created this task. If it
                        # failed, keep the remaining slots on the same grid.
                        schedule_time = max(now, schedule_time)

                if not self._create(task_name, schedule_time, f"{self._collect_url}?source={source}"):
                    continue
                if offset not in enqueued:
                    enqueued.append(offset)

        return enqueued

    def schedule_retry(self, source: str, stale_last_updated_ms: int, attempt: int, now: datetime) -> bool:
        """Fetch again RETRY_DELAY_SECONDS from now. Named after the stale book, so fetches
        that saw the same book schedule one retry between them. Returns whether it was new."""
        return self._create(
            f"{self._parent}/tasks/{source}-retry-{stale_last_updated_ms}-{attempt}",
            now + timedelta(seconds=RETRY_DELAY_SECONDS),
            f"{self._collect_url}?source={source}&attempt={attempt}",
        )

    def _create(self, task_name: str, schedule_time: datetime, url: str) -> bool:
        from google.api_core.exceptions import AlreadyExists
        from google.cloud import tasks_v2

        task = tasks_v2.Task(
            name=task_name,
            schedule_time=schedule_time,
            http_request=tasks_v2.HttpRequest(
                http_method=tasks_v2.HttpMethod.POST,
                url=url,
                headers={SCHEDULE_HEADER: str(round(schedule_time.timestamp() * 1000))},
                oidc_token=tasks_v2.OidcToken(service_account_email=self._oidc_email),
            ),
        )
        try:
            self._client.create_task(parent=self._parent, task=task)
        except AlreadyExists:
            return False
        return True


def parse_offsets(raw: str) -> tuple[int, ...]:
    offsets = tuple(int(part) for part in raw.split(",") if part.strip())
    if not offsets:
        raise ValueError("FANOUT_OFFSETS is empty")
    if any(offset < 0 or offset >= 60 for offset in offsets):
        raise ValueError(f"offsets must fall inside one minute: {raw!r}")
    if len(set(offsets)) != len(offsets):
        raise ValueError(f"offsets must be distinct: {raw!r}")
    return offsets
