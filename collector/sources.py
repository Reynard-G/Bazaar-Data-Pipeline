"""Endpoints the collector knows how to snapshot."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    # Top-level field whose size is recorded as a cheap sanity metric.
    count_field: str
    # How often Hypixel publishes a new copy, for a source published on a fixed grid. The
    # fan-out times its fetches against that grid, and a copy older than one period that was
    # already stored is fetched again.
    publication_period_ms: int | None = None


SOURCES: dict[str, Source] = {
    "bazaar": Source("bazaar", "https://api.hypixel.net/v2/skyblock/bazaar", "products", publication_period_ms=20_000),
    "items": Source("items", "https://api.hypixel.net/v2/resources/skyblock/items", "items"),
    # Derpy quadruples Bazaar tax when elected, and Hypixel serves only the current mayor, so a
    # day not fetched is lost. There is no list to count: mayor has to be present and non-empty.
    "election": Source("election", "https://api.hypixel.net/v2/resources/skyblock/election", "mayor"),
}
