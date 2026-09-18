"""Sub-minute collection via Cloud Tasks.

Cloud Scheduler cron cannot express intervals shorter than a minute, and sleeping inside a
Cloud Run request bills the container for the wait. Cloud Tasks holds the delay instead:
one scheduler tick enqueues several tasks with staggered schedule_time values, and the
container only wakes for the fetch itself.
"""

from __future__ import annotations

from datetime import datetime, timedelta

DEFAULT_OFFSETS = (0, 20, 40)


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
    ) -> None:
        from google.cloud import tasks_v2  # lazy import: tests and local runs don't need it

        self._client = client or tasks_v2.CloudTasksClient()
        self._parent = self._client.queue_path(project, location, queue)
        self._collect_url = collect_url
        self._oidc_email = oidc_email
        self._offsets = offsets_seconds

    def schedule(self, source: str, now: datetime) -> list[int]:
        """Enqueue one collect task per offset. Returns the offsets that were newly enqueued."""
        from google.api_core.exceptions import AlreadyExists
        from google.cloud import tasks_v2

        # Floored to the minute so a scheduler retry within the same tick reuses the same
        # task names and is deduplicated by Cloud Tasks instead of double-enqueueing.
        tick = int(now.timestamp()) // 60 * 60
        enqueued = []
        for offset in self._offsets:
            task = tasks_v2.Task(
                name=f"{self._parent}/tasks/{source}-{tick}-{offset}",
                schedule_time=now + timedelta(seconds=offset),
                http_request=tasks_v2.HttpRequest(
                    http_method=tasks_v2.HttpMethod.POST,
                    url=f"{self._collect_url}?source={source}",
                    oidc_token=tasks_v2.OidcToken(service_account_email=self._oidc_email),
                ),
            )
            try:
                self._client.create_task(parent=self._parent, task=task)
            except AlreadyExists:
                continue
            enqueued.append(offset)
        return enqueued


def parse_offsets(raw: str) -> tuple[int, ...]:
    offsets = tuple(int(part) for part in raw.split(",") if part.strip())
    if not offsets:
        raise ValueError("FANOUT_OFFSETS is empty")
    if any(offset < 0 or offset >= 60 for offset in offsets):
        raise ValueError(f"offsets must fall inside one minute: {raw!r}")
    if len(set(offsets)) != len(offsets):
        raise ValueError(f"offsets must be distinct: {raw!r}")
    return offsets
