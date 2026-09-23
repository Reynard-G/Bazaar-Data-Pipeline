"""Date and timestamp literals that name the same value on every host."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from pyspark.sql import Column
from pyspark.sql import functions as F

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def timestamp_literal(moment: datetime) -> Column:
    """A timestamp column holding one instant, built from epoch microseconds.

    F.lit(datetime) converts a naive value through the Python process's local zone, not
    the Spark session's, so the same batch stamped a different instant on a host off UTC.
    Epoch microseconds leave nothing to interpret, and naive input is refused rather than
    guessed at, because a guess is how the host's zone got in.
    """
    if moment.tzinfo is None:
        raise ValueError(f"{moment!r} is naive; pass a timezone-aware datetime")
    return F.timestamp_micros(F.lit((moment - EPOCH) // timedelta(microseconds=1)))


def date_literal(day: date) -> Column:
    """A date column holding one calendar day, built from its ISO text.

    A datetime is refused even though Python counts it as a date: it would be truncated to
    its own local day, which for an aware value off UTC can be the wrong one.
    """
    if isinstance(day, datetime):
        raise TypeError(f"{day!r} is a datetime; pass the date it belongs to")
    return F.lit(day.isoformat()).cast("date")
