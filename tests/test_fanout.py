import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from tests.servers import request, running
from tests.test_core import BrokenSink, FakeFetcher, bazaar_body, response

from collector.__main__ import CollectorHandler, CollectorHTTPServer
from collector.core import FetchRecord, Outcome
from collector.fetch import FetchError
from collector.fanout import DEFAULT_OFFSETS, PublicationGrid, TaskFanout, needs_retry, parse_offsets
from collector.sinks import LocalSink
from collector.sources import SOURCES

TICK = datetime(2026, 9, 18, 10, 30, 17, 500000, tzinfo=timezone.utc)
PARENT = "projects/p/locations/us-central1/queues/bazaar-fanout"


class FakeTasksClient:
    """Stands in for CloudTasksClient, recording created tasks and replaying name collisions."""

    def __init__(self, already_exists: set[str] | None = None):
        self.created = []
        self._already_exists = already_exists or set()

    def queue_path(self, project, location, queue):
        return f"projects/{project}/locations/{location}/queues/{queue}"

    def create_task(self, parent, task):
        from google.api_core.exceptions import AlreadyExists

        if task.name in self._already_exists:
            raise AlreadyExists(task.name)
        self.created.append(task)
        return task


class StubFanout:
    def __init__(self, result=None, error=None, retry_error=None):
        self.calls = []
        self.retries = []
        self._result = result if result is not None else list(DEFAULT_OFFSETS)
        self._error = error
        self._retry_error = retry_error

    def schedule(self, source, now, last_published_ms=None):
        self.calls.append((source, now, last_published_ms))
        if self._error:
            raise self._error
        return self._result

    def schedule_retry(self, source, stale_last_updated_ms, attempt, now):
        if self._retry_error:
            raise self._retry_error
        self.retries.append((source, stale_last_updated_ms, attempt))
        return True


def make_fanout(client, offsets=DEFAULT_OFFSETS, lookahead_minutes=0, phase_seconds=4):
    return TaskFanout(
        project="p",
        location="us-central1",
        queue="bazaar-fanout",
        collect_url="https://collector.example/collect",
        oidc_email="scheduler@p.iam.gserviceaccount.com",
        offsets_seconds=offsets,
        client=client,
        lookahead_minutes=lookahead_minutes,
        phase_seconds=phase_seconds,
    )


def enqueue(tmp_path, fanout, source: str = "bazaar") -> tuple[int, dict]:
    server = CollectorHTTPServer(
        ("127.0.0.1", 0), CollectorHandler, None, LocalSink(tmp_path), "bazaar", fanout
    )
    with running(server) as port:
        return request(port, "POST", f"/enqueue?source={source}")


def test_one_tick_schedules_a_task_at_every_offset():
    client = FakeTasksClient()
    enqueued = make_fanout(client).schedule("bazaar", TICK)

    assert enqueued == [0, 20, 40]
    assert [(task.schedule_time - TICK).total_seconds() for task in client.created] == [0, 20, 40]


def test_tasks_target_the_collect_url_for_their_source():
    client = FakeTasksClient()
    make_fanout(client).schedule("items", TICK)

    for task in client.created:
        assert task.http_request.url == "https://collector.example/collect?source=items"
        assert task.http_request.oidc_token.service_account_email == "scheduler@p.iam.gserviceaccount.com"


def test_task_names_are_floored_to_the_minute_so_a_retry_deduplicates():
    first = FakeTasksClient()
    make_fanout(first).schedule("bazaar", TICK)
    names = {task.name for task in first.created}

    # A scheduler retry later in the same minute must produce the identical names.
    retry = FakeTasksClient(already_exists=names)
    enqueued = make_fanout(retry).schedule("bazaar", TICK.replace(second=59, microsecond=0))

    assert enqueued == []
    assert retry.created == []


def test_the_next_minute_gets_fresh_task_names():
    client = FakeTasksClient()
    fanout = make_fanout(client)
    fanout.schedule("bazaar", TICK)
    fanout.schedule("bazaar", TICK.replace(minute=31))

    assert len({task.name for task in client.created}) == 6


@pytest.mark.parametrize(
    "raw, expected",
    [("0,20,40", (0, 20, 40)), ("0", (0,)), (" 0 , 30 ", (0, 30)), ("0,15,30,45", (0, 15, 30, 45))],
)
def test_parse_offsets_accepts_valid_schedules(raw, expected):
    assert parse_offsets(raw) == expected


@pytest.mark.parametrize("raw", ["", "0,60", "0,-20", "0,20,20", "0,abc"])
def test_parse_offsets_rejects_invalid_schedules(raw):
    with pytest.raises(ValueError):
        parse_offsets(raw)


def test_enqueue_endpoint_reports_the_offsets_it_scheduled(tmp_path):
    fanout = StubFanout()
    status, body = enqueue(tmp_path, fanout)

    assert status == 200
    assert body == {"source": "bazaar", "enqueued": [0, 20, 40]}
    assert fanout.calls[0][0] == "bazaar"


def test_enqueue_without_a_configured_queue_is_unavailable(tmp_path):
    status, body = enqueue(tmp_path, None)

    assert status == 503
    assert "TASKS_QUEUE" in body["error"]


def test_enqueue_rejects_an_unknown_source(tmp_path):
    status, body = enqueue(tmp_path, StubFanout(), source="auctions")

    assert status == 400
    assert "auctions" in body["error"]


def test_a_failed_enqueue_fails_the_tick_instead_of_reporting_success(tmp_path):
    status, body = enqueue(tmp_path, StubFanout(error=RuntimeError("queue unreachable")))

    assert status == 500
    assert "queue unreachable" in body["error"]


def test_lookahead_preschedules_next_minute():
    client = FakeTasksClient()
    fanout = make_fanout(client, lookahead_minutes=1)
    enqueued = fanout.schedule("bazaar", TICK)

    assert enqueued == [0, 20, 40]
    assert len(client.created) == 6
    names = [task.name for task in client.created]
    assert any("1789727400" in name for name in names)  # current minute tick (10:30:00)
    assert any("1789727460" in name for name in names)  # next minute tick (10:31:00)


def test_lookahead_deduplicates_when_next_minute_arrives():
    client = FakeTasksClient()
    fanout = make_fanout(client, lookahead_minutes=1)
    fanout.schedule("bazaar", TICK)
    assert len(client.created) == 6

    # Next tick at 10:31 should see 10:31 already exists and pre-enqueue 10:32
    client_with_existing = FakeTasksClient(already_exists={t.name for t in client.created})
    fanout2 = make_fanout(client_with_existing, lookahead_minutes=1)
    fanout2.schedule("bazaar", TICK.replace(minute=31))

    # Newly created tasks should strictly be for 10:32 (tick 1789727520)
    assert len(client_with_existing.created) == 3
    for task in client_with_existing.created:
        assert "1789727520" in task.name


def test_lookahead_immune_to_scheduler_dispatch_jitter():
    # If scheduler arrives late at 10:30:36 (36s jitter at top of the hour),
    # lookahead tasks for 10:31 should be anchored to phase_seconds (e.g. :04),
    # NOT carrying over the 36s delay.
    client = FakeTasksClient()
    late_tick = TICK.replace(second=36, microsecond=0)
    fanout = make_fanout(client, lookahead_minutes=1, phase_seconds=4)
    fanout.schedule("bazaar", late_tick)

    # Future minute tasks (10:31) must have schedule_time at :04, :24, :44
    future_tasks = [t for t in client.created if "1789727460" in t.name]
    assert len(future_tasks) == 3
    expected_times = [
        datetime(2026, 9, 18, 10, 31, 4, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 24, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 44, tzinfo=timezone.utc),
    ]
    assert [t.schedule_time for t in future_tasks] == expected_times


def test_lookahead_phase_is_fixed_even_when_the_scheduler_is_on_time():
    # Deriving the phase from arrival time reintroduces the jitter the lookahead removes:
    # arriving at :01 anchors the next minute to :01/:21/:41, then arriving at :14 anchors
    # the one after to :14/:34/:54, leaving 33s between :41 and :14 and losing an update.
    client = FakeTasksClient()
    on_time = TICK.replace(second=1, microsecond=0)
    fanout = make_fanout(client, lookahead_minutes=1, phase_seconds=4)
    fanout.schedule("bazaar", on_time)

    future_tasks = [task for task in client.created if "1789727460" in task.name]
    assert [task.schedule_time for task in future_tasks] == [
        datetime(2026, 9, 18, 10, 31, 4, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 24, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 44, tzinfo=timezone.utc),
    ]


def epoch_ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def next_minute_times(client) -> list[datetime]:
    return [task.schedule_time for task in client.created if "1789727460" in task.name]


def test_lookahead_follows_the_publication_grid():
    # Hypixel published at 10:29:42.75, so its grid sits at :02.75 past every 20 s; the
    # next minute fetches 10 s after each publication, whatever phase_seconds says.
    client = FakeTasksClient()
    fanout = make_fanout(client, lookahead_minutes=1, phase_seconds=4)
    fanout.schedule("bazaar", TICK, last_published_ms=epoch_ms(datetime(2026, 9, 18, 10, 29, 42, 750000, tzinfo=timezone.utc)))

    assert next_minute_times(client) == [
        datetime(2026, 9, 18, 10, 31, 12, 750000, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 32, 750000, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 52, 750000, tzinfo=timezone.utc),
    ]


def test_lookahead_wraps_the_grid_phase_into_one_publication_period():
    # A grid at :18.7 plus the 10 s margin is :28.7, the same instant as :08.7 of the period.
    client = FakeTasksClient()
    fanout = make_fanout(client, lookahead_minutes=1, phase_seconds=4)
    fanout.schedule("bazaar", TICK, last_published_ms=epoch_ms(datetime(2026, 9, 18, 10, 29, 58, 700000, tzinfo=timezone.utc)))

    assert next_minute_times(client) == [
        datetime(2026, 9, 18, 10, 31, 8, 700000, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 28, 700000, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 48, 700000, tzinfo=timezone.utc),
    ]


@pytest.mark.parametrize("arrival,expected", [
    (4, [16_400, 36_400, 56_400]),  # Dec 10, 22:35 UTC, after a failed enqueue.
    (20, [20_000, 36_400, 56_400]),  # Fetch the still-current book immediately.
    (36, [36_400, 56_400]),  # Do not send a burst for superseded books.
    (59, [59_000]),
])
def test_missing_lookahead_recovers_on_grid(arrival, expected):
    client = FakeTasksClient()
    minute = TICK.replace(second=0, microsecond=0)
    base = epoch_ms(minute)
    fanout = make_fanout(client, lookahead_minutes=1)
    fanout.schedule("bazaar", minute + timedelta(seconds=arrival), base - 13_600)
    times = [epoch_ms(task.schedule_time) - base for task in client.created]
    assert times == expected + [76_400, 96_400, 116_400]


def test_instances_do_not_share_unconfirmed_publications():
    first, second = PublicationGrid(20_000), PublicationGrid(20_000)
    first.observe(10_010)
    first.observe(29_990)  # A 20 ms change must not introduce a 39.98 s interval.
    assert first.anchor_ms == 10_010
    first.observe(54_010)
    assert second.anchor_ms is None
    second.observe(74_010)
    assert first.anchor_ms == 10_010
    assert second.anchor_ms == 74_010


def test_cold_start_from_a_book_four_seconds_late():
    grid = PublicationGrid(20_000)
    grid.observe(10_400)
    grid.observe(26_400)
    assert grid.anchor_ms == 26_400


def test_lookahead_keeps_the_fixed_phase_when_offsets_are_off_the_publication_grid():
    # With offsets 0 and 30, no single phase puts both fetches after a publication.
    client = FakeTasksClient()
    fanout = make_fanout(client, offsets=(0, 30), lookahead_minutes=1, phase_seconds=4)
    fanout.schedule("bazaar", TICK, last_published_ms=epoch_ms(datetime(2026, 9, 18, 10, 29, 42, 750000, tzinfo=timezone.utc)))

    assert next_minute_times(client) == [
        datetime(2026, 9, 18, 10, 31, 4, tzinfo=timezone.utc),
        datetime(2026, 9, 18, 10, 31, 34, tzinfo=timezone.utc),
    ]


def fetched(outcome: Outcome, lag_ms: int | None, source: str = "bazaar") -> FetchRecord:
    return FetchRecord(source, "abc123", "2026-09-18T10:30:17+00:00", outcome, source_lag_ms=lag_ms)


@pytest.mark.parametrize(
    "outcome, lag_ms, attempt, source, expected",
    [
        # The book is at least one publication old, and this book was already stored: the
        # fetch arrived before Hypixel served the next one.
        (Outcome.DUPLICATE, 24_000, 0, "bazaar", True),
        (Outcome.DUPLICATE, 24_000, 1, "bazaar", True),
        (Outcome.DUPLICATE, 24_000, 2, "bazaar", False),  # the last retry
        # Under 20 s the book is still the newest; at 60 s or more Hypixel has stalled.
        (Outcome.DUPLICATE, 19_600, 0, "bazaar", False),
        (Outcome.DUPLICATE, 60_000, 0, "bazaar", False),
        (Outcome.STORED, 24_000, 0, "bazaar", False),
        (Outcome.DUPLICATE, None, 0, "bazaar", False),
        # The election resource publishes on no fixed grid, so its age says nothing.
        (Outcome.DUPLICATE, 24_000, 0, "election", False),
    ],
)
def test_only_a_stale_duplicate_is_fetched_again(outcome, lag_ms, attempt, source, expected):
    assert needs_retry(fetched(outcome, lag_ms, source), SOURCES[source], attempt) is expected


def test_a_retry_fetches_again_a_few_seconds_later():
    client = FakeTasksClient()
    fanout = make_fanout(client)

    assert fanout.schedule_retry("bazaar", 1789727398750, 1, TICK) is True
    [task] = client.created
    assert task.name == f"{PARENT}/tasks/bazaar-retry-1789727398750-1"
    assert task.schedule_time == TICK + timedelta(seconds=4)
    assert task.http_request.url == "https://collector.example/collect?source=bazaar&attempt=1"


def test_a_retry_is_scheduled_once_per_book_and_attempt():
    client = FakeTasksClient(already_exists={f"{PARENT}/tasks/bazaar-retry-1789727398750-1"})
    fanout = make_fanout(client)

    assert fanout.schedule_retry("bazaar", 1789727398750, 1, TICK) is False
    assert client.created == []


def serve(tmp_path, fanout, body: bytes) -> CollectorHTTPServer:
    return CollectorHTTPServer(
        ("127.0.0.1", 0), CollectorHandler, FakeFetcher(response(body)), LocalSink(tmp_path), "bazaar", fanout
    )


def test_enqueue_follows_the_latest_publication_this_instance_fetched(tmp_path):
    fanout = StubFanout()
    published = epoch_ms(datetime(2026, 9, 18, 10, 29, 42, 750000, tzinfo=timezone.utc))
    with running(serve(tmp_path, fanout, bazaar_body(lastUpdated=published))) as port:
        request(port, "POST", "/enqueue?source=bazaar")
        request(port, "POST", "/collect?source=bazaar")
        request(port, "POST", "/enqueue?source=bazaar")

    assert [call[2] for call in fanout.calls] == [None, published]


def grid_after_fetching(tmp_path, *published: datetime) -> int:
    """The publication the fan-out is handed after this instance fetched each book in turn."""
    fanout = StubFanout()
    server = serve(tmp_path, fanout, b"")
    with running(server) as port:
        for moment in published:
            server.fetcher = FakeFetcher(response(bazaar_body(lastUpdated=epoch_ms(moment))))
            request(port, "POST", "/collect?source=bazaar")
        request(port, "POST", "/enqueue?source=bazaar")
    return fanout.calls[-1][2]


def test_a_late_publication_does_not_move_the_grid(tmp_path):
    # Found 2026-11-14: with the grid at :08.96 the fetch phase sat 1 s from its wrap, and one
    # book published 1.2 s late moved a minute's tasks from :19/:39/:59 to :01/:21/:41, a
    # duplicate, then a 38 s gap and a lost book.
    on_grid = datetime(2026, 11, 7, 0, 16, 8, 960000, tzinfo=timezone.utc)
    late = datetime(2026, 11, 7, 0, 16, 30, 160000, tzinfo=timezone.utc)

    assert grid_after_fetching(tmp_path, on_grid, late) == epoch_ms(on_grid)


def test_a_restart_that_moves_the_grid_is_followed(tmp_path):
    before = datetime(2026, 11, 4, 3, 0, 2, 750000, tzinfo=timezone.utc)
    after = datetime(2026, 11, 4, 3, 5, 6, 0, tzinfo=timezone.utc)

    assert grid_after_fetching(tmp_path, before, after) == epoch_ms(after)


def test_an_on_time_book_corrects_a_grid_first_read_from_a_late_one(tmp_path):
    # Hypixel publishes late, never early, so a book ahead of the remembered grid shows the
    # remembered one was late.
    late = datetime(2026, 11, 7, 0, 16, 10, 160000, tzinfo=timezone.utc)
    on_grid = datetime(2026, 11, 7, 0, 16, 28, 960000, tzinfo=timezone.utc)

    assert grid_after_fetching(tmp_path, late, on_grid) == epoch_ms(on_grid)


# Dec 13 UTC. Source timestamps in ms relative to a nearby minute boundary,
# before, during and after each observed late publication.
@pytest.mark.parametrize("before,late,after", [
    pytest.param(26419, 51359, 66429, id="01-00"),
    pytest.param(26430, 50850, 66435, id="14-45"),
    pytest.param(26427, 50112, 66443, id="15-10"),
    pytest.param(26474, 50375, 66421, id="17-33"),
    pytest.param(46413, 73080, 86422, id="19-16"),
    pytest.param(26426, 50657, 66474, id="19-49"),
])
def test_isolated_delay_keeps_lookahead_spacing(tmp_path, monkeypatch, before, late, after):
    client = FakeTasksClient()
    fanout = make_fanout(client, lookahead_minutes=1)
    minute = TICK.replace(second=0, microsecond=0)
    base = epoch_ms(minute)
    # Replay the ordering of observations at three enqueue calls. Include a
    # delayed tick and a duplicate enqueue of each already scheduled minute.
    server = serve(tmp_path, fanout, b"")
    with running(server) as port:
        for index, (offset, jitter) in enumerate([(before, 4), (late, 36), (after, 7)]):
            server.fetcher = FakeFetcher(response(bazaar_body(lastUpdated=base + offset)))
            assert request(port, "POST", "/collect")[0] == 200
            now = minute + timedelta(minutes=index + 1, seconds=jitter)
            monkeypatch.setattr("collector.__main__.utc_now", lambda: now)
            assert request(port, "POST", "/enqueue")[0] == 200
            client._already_exists.update(task.name for task in client.created)
            assert request(port, "POST", "/enqueue")[1]["enqueued"] == []
    times = [epoch_ms(task.schedule_time) for task in client.created[3:]]
    assert len(times) == 9
    assert times[0] == base + 120_000 + (before + 10_000) % 20_000
    assert all(19_900 <= b - a <= 20_100 for a, b in zip(times, times[1:]))


@pytest.mark.parametrize("offsets,expected", [
    ([0, 24_000, 24_000, 0, 20_000], 0),  # Duplicate and older responses cannot confirm.
    ([0, 24_000, 44_025], 44_025),  # Persistent new publication phase.
    ([0, 24_000, 40_000, 64_000], 0),  # On-time book breaks confirmation.
    ([0, 24_000, 48_000], 0),  # Different displacements.
    ([0, 31_049, 40_000], 0),  # Dec 11 delay exceeded half a period.
    ([0, 83_250], 83_250),  # Restart after a publishing pause.
    ([0, 20_000, 39_980], 0),  # Millisecond noise across the phase boundary.
    ([0, 24_000, 44_000, 40_000], 44_000),  # Late response cannot undo confirmation.
])
def test_publication_changes_require_evidence(tmp_path, offsets, expected):
    start = TICK.replace(second=10, microsecond=10000)
    moments = [start + timedelta(milliseconds=offset) for offset in offsets]
    assert grid_after_fetching(tmp_path, *moments) == epoch_ms(start) + expected


def test_a_stale_duplicate_schedules_a_retry(tmp_path):
    fanout = StubFanout()
    stale = int(time.time() * 1000) - 24_000
    with running(serve(tmp_path, fanout, bazaar_body(lastUpdated=stale))) as port:
        first = request(port, "POST", "/collect?source=bazaar")
        second = request(port, "POST", "/collect?source=bazaar")

    assert first[1]["outcome"] == "stored"
    assert second[1]["outcome"] == "duplicate"
    assert fanout.retries == [("bazaar", stale, 1)]


def test_the_last_retry_is_not_retried_again(tmp_path):
    fanout = StubFanout()
    stale = int(time.time() * 1000) - 24_000
    with running(serve(tmp_path, fanout, bazaar_body(lastUpdated=stale))) as port:
        request(port, "POST", "/collect?source=bazaar")
        status, body = request(port, "POST", "/collect?source=bazaar&attempt=2")

    assert (status, body["outcome"]) == (200, "duplicate")
    assert fanout.retries == []


def test_a_failed_retry_still_reports_the_fetch(tmp_path):
    fanout = StubFanout(retry_error=RuntimeError("queue unreachable"))
    stale = int(time.time() * 1000) - 24_000
    with running(serve(tmp_path, fanout, bazaar_body(lastUpdated=stale))) as port:
        request(port, "POST", "/collect?source=bazaar")
        status, body = request(port, "POST", "/collect?source=bazaar")

    assert (status, body["outcome"]) == (200, "duplicate")
    assert "queue unreachable" in body["retry_error"]


def test_collect_rejects_a_malformed_attempt(tmp_path):
    with running(serve(tmp_path, StubFanout(), bazaar_body())) as port:
        status, body = request(port, "POST", "/collect?source=bazaar&attempt=x")

    assert status == 400
    assert "attempt" in body["error"]


def collect_once(fetcher, sink) -> tuple[int, dict]:
    server = CollectorHTTPServer(("127.0.0.1", 0), CollectorHandler, fetcher, sink, "bazaar", StubFanout())
    with running(server) as port:
        return request(port, "POST", "/collect?source=bazaar")


def test_collect_answers_200_when_hypixel_cannot_be_reached(tmp_path):
    status, body = collect_once(FakeFetcher(FetchError("ConnectTimeout: timed out")), LocalSink(tmp_path))

    assert (status, body["outcome"]) == (200, "network_error")


def test_collect_answers_200_when_hypixel_answers_an_error(tmp_path):
    status, body = collect_once(FakeFetcher(response(b"Service Unavailable", status=503)), LocalSink(tmp_path))

    assert (status, body["outcome"]) == (200, "http_error")


def test_collect_answers_500_when_our_write_fails():
    status, body = collect_once(FakeFetcher(response(bazaar_body())), BrokenSink())

    assert (status, body["outcome"]) == (500, "sink_error")


def test_task_schedule_is_sent_on_initial_and_retry_requests():
    client = FakeTasksClient()
    fanout = make_fanout(client, lookahead_minutes=1)
    fanout.schedule("bazaar", TICK)
    fanout.schedule_retry("bazaar", epoch_ms(TICK), 1, TICK)
    for task in client.created:
        assert task.http_request.headers["X-Bazaar-Scheduled-Ms"] == str(epoch_ms(task.schedule_time))


@pytest.mark.parametrize("header", [None, "invalid", str(epoch_ms(TICK))])
@pytest.mark.parametrize("failed", [True, False])
def test_schedule_lag_survives_upstream_failure_and_missing_headers(header, failed, tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from urllib.parse import urlparse

    handler = object.__new__(CollectorHandler)
    handler.headers = {} if header is None else {"X-Bazaar-Scheduled-Ms": header}
    handler.server = SimpleNamespace(
        default_source="bazaar", grids={"bazaar": PublicationGrid(20_000)}, fanout=None, log_sink=None,
        fetcher=FakeFetcher(FetchError("timeout") if failed else response(bazaar_body())), sink=LocalSink(tmp_path),
    )
    statuses = []
    handler._send_json = lambda status, body: statuses.append(status)
    monkeypatch.setattr("collector.__main__.utc_now", lambda: TICK + timedelta(milliseconds=12500))
    handler._handle_collect(urlparse("/collect"))
    assert statuses == [200]
    log = json.loads(capsys.readouterr().out)
    assert log["outcome"] == ("network_error" if failed else "stored")
    assert log["handler_started_ms"] == epoch_ms(TICK) + 12500
    assert log["scheduled_at_ms"] == (epoch_ms(TICK) if header == str(epoch_ms(TICK)) else None)
    assert log["schedule_lag_ms"] == (12500 if header == str(epoch_ms(TICK)) else None)
