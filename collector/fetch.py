"""HTTP fetching with small, bounded retries.

The scheduler fires every minute, so retries here stay short: the next run is the real retry.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import MaxRetryError, ProtocolError
from urllib3.util.retry import Retry


# (connect, read) seconds. Cloud Run ends a request at 30 s, and a fetch that outlives it
# leaves a bare 504 with no logged reason. The slowest successful fetch of 33,525 between
# 2026-09-23 and 09-30 took 8.4 s, so 15 s still waits out a slow Hypixel.
DEFAULT_TIMEOUT = (3.0, 15.0)


class FetchError(Exception):
    """The request never produced an HTTP response (DNS failure, refused connection, timeout)."""


@dataclass(frozen=True)
class FetchResult:
    status: int
    body: bytes
    cache_control: str | None
    latency_ms: int


class Fetcher(Protocol):
    def get(self, url: str) -> FetchResult: ...


class HttpFetcher:
    def __init__(
        self,
        user_agent: str,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        retries: int = 2,
        backoff_factor: float = 1.0,
    ) -> None:
        retry = Retry(
            total=retries,
            # A read timeout repeats for as long as the source is down, so retrying one only
            # stacks timeouts; the next scheduled fetch is the real retry. Refused
            # connections, 429 and 5xx fail fast and are still retried.
            read=0,
            backoff_factor=backoff_factor,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            # A Retry-After of 30 s or more would hold the request past Cloud Run's limit.
            respect_retry_after_header=False,
            raise_on_status=False,  # return the last response instead of raising
        )
        self._session = requests.Session()
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)
        self._session.headers["User-Agent"] = user_agent
        # Hypixel's edge closes idle connections unpredictably (from 2026-10-13), and a fetch
        # sent on one as it closes fails at once with no response.
        self._session.headers["Connection"] = "close"
        self._timeout = timeout

    def get(self, url: str) -> FetchResult:
        started = time.monotonic()
        try:
            try:
                response = self._session.get(url, timeout=self._timeout)
            except requests.ConnectionError as exc:
                # urllib3 counts a connection closed without a response as a read error, which
                # read=0 stops it retrying along with timeouts. Hypixel's took about 20 ms, so retry once.
                if not _closed_without_response(exc):
                    raise
                response = self._session.get(url, timeout=self._timeout)
        except requests.RequestException as exc:
            raise FetchError(f"{type(exc).__name__}: {exc}") from exc
        return FetchResult(
            status=response.status_code,
            body=response.content,  # exact bytes as served (transfer gzip already decoded)
            cache_control=response.headers.get("Cache-Control"),
            latency_ms=round((time.monotonic() - started) * 1000),
        )


def _closed_without_response(error: requests.ConnectionError) -> bool:
    cause = error.args[0] if error.args else None
    if isinstance(cause, MaxRetryError):
        cause = cause.reason
    return isinstance(cause, ProtocolError)
