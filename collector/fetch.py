"""HTTP fetching with small, bounded retries.

The scheduler fires every minute, so retries here stay short: the next run is the real retry.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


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
        timeout: tuple[float, float] = (5.0, 20.0),  # (connect, read) seconds
        retries: int = 2,
        backoff_factor: float = 1.0,
    ) -> None:
        retry = Retry(
            total=retries,
            backoff_factor=backoff_factor,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
            raise_on_status=False,  # return the last response instead of raising
        )
        self._session = requests.Session()
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)
        self._session.headers["User-Agent"] = user_agent
        self._timeout = timeout

    def get(self, url: str) -> FetchResult:
        started = time.monotonic()
        try:
            response = self._session.get(url, timeout=self._timeout)
        except requests.RequestException as exc:
            raise FetchError(f"{type(exc).__name__}: {exc}") from exc
        return FetchResult(
            status=response.status_code,
            body=response.content,  # exact bytes as served (transfer gzip already decoded)
            cache_control=response.headers.get("Cache-Control"),
            latency_ms=round((time.monotonic() - started) * 1000),
        )
