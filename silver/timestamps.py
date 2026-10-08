"""SQL for instants and days that names the same value whatever zone the session is on.

DuckDB reads a naive timestamp, and renders a TIMESTAMPTZ as a day or a clock time, in the
session's zone, which is the host's unless set. Every instant here is built from epoch time
and every day is taken in UTC, so nothing silver writes depends on where it runs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def timestamp_literal(moment: datetime) -> str:
    """A TIMESTAMPTZ expression holding one instant, built from epoch microseconds.

    Naive input is refused rather than guessed at, because a guess is how the host's zone
    gets in.
    """
    if moment.tzinfo is None:
        raise ValueError(f"{moment!r} is naive; pass a timezone-aware datetime")
    micros = (moment - EPOCH) // timedelta(microseconds=1)
    return f"(make_timestamp({micros}::BIGINT) AT TIME ZONE 'UTC')"


def from_epoch_ms(column: str) -> str:
    """A TIMESTAMPTZ expression from epoch milliseconds, such as Hypixel's lastUpdated."""
    return f"(epoch_ms({column}) AT TIME ZONE 'UTC')"


def date_literal(day: date) -> str:
    """A DATE expression holding one calendar day.

    A datetime is refused even though Python counts it as a date: it would be truncated to
    its own local day, which for an aware value off UTC can be the wrong one.
    """
    if isinstance(day, datetime):
        raise TypeError(f"{day!r} is a datetime; pass the date it belongs to")
    return f"DATE '{day.isoformat()}'"


def utc_day(instant: str) -> str:
    """The UTC calendar day of a TIMESTAMPTZ expression, as YYYY-MM-DD."""
    return f"strftime({instant} AT TIME ZONE 'UTC', '%Y-%m-%d')"
