import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone

import pytest

from collector.__main__ import CollectorHandler, CollectorHTTPServer
from collector.fanout import DEFAULT_OFFSETS, TaskFanout, parse_offsets
from collector.sinks import LocalSink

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
    def __init__(self, result=None, error=None):
        self.calls = []
        self._result = result if result is not None else list(DEFAULT_OFFSETS)
        self._error = error

    def schedule(self, source, now):
        self.calls.append((source, now))
        if self._error:
            raise self._error
        return self._result


def make_fanout(client, offsets=DEFAULT_OFFSETS):
    return TaskFanout(
        project="p",
        location="us-central1",
        queue="bazaar-fanout",
        collect_url="https://collector.example/collect",
        oidc_email="scheduler@p.iam.gserviceaccount.com",
        offsets_seconds=offsets,
        client=client,
    )


def post(port: str | int, path: str) -> tuple[int, dict]:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST")
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read().decode())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode())


def serve(tmp_path, fanout):
    server = CollectorHTTPServer(
        ("127.0.0.1", 0), CollectorHandler, None, LocalSink(tmp_path), "bazaar", fanout
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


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
    server = serve(tmp_path, fanout)
    try:
        status, body = post(server.server_address[1], "/enqueue?source=bazaar")
    finally:
        server.shutdown()

    assert status == 200
    assert body == {"source": "bazaar", "enqueued": [0, 20, 40]}
    assert fanout.calls[0][0] == "bazaar"


def test_enqueue_without_a_configured_queue_is_unavailable(tmp_path):
    server = serve(tmp_path, None)
    try:
        status, body = post(server.server_address[1], "/enqueue?source=bazaar")
    finally:
        server.shutdown()

    assert status == 503
    assert "TASKS_QUEUE" in body["error"]


def test_enqueue_rejects_an_unknown_source(tmp_path):
    server = serve(tmp_path, StubFanout())
    try:
        status, body = post(server.server_address[1], "/enqueue?source=auctions")
    finally:
        server.shutdown()

    assert status == 400
    assert "auctions" in body["error"]


def test_a_failed_enqueue_fails_the_tick_instead_of_reporting_success(tmp_path):
    server = serve(tmp_path, StubFanout(error=RuntimeError("queue unreachable")))
    try:
        status, body = post(server.server_address[1], "/enqueue?source=bazaar")
    finally:
        server.shutdown()

    assert status == 500
    assert "queue unreachable" in body["error"]
