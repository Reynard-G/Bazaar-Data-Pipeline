"""Endpoints the collector knows how to snapshot."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    # Top-level field whose size is recorded as a cheap sanity metric.
    count_field: str


SOURCES: dict[str, Source] = {
    "bazaar": Source("bazaar", "https://api.hypixel.net/v2/skyblock/bazaar", "products"),
    "items": Source("items", "https://api.hypixel.net/v2/resources/skyblock/items", "items"),
}
