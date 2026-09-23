"""Date and timestamp literals: the same value whatever zone the host is on."""

from datetime import date, datetime, timedelta, timezone

import pytest
from pyspark.sql import functions as F

from silver.timestamps import date_literal, timestamp_literal

MIDNIGHT = datetime(2026, 9, 19, tzinfo=timezone.utc)
MIDNIGHT_MICROS = 1_789_776_000_000_000


def test_a_literal_names_the_same_instant_on_a_host_off_utc(spark, host_off_utc):
    # F.lit on a naive datetime converts through the process zone, so on this host it
    # would land five hours late. The epoch value is compared so nothing converts back.
    row = spark.range(1).select(F.unix_micros(timestamp_literal(MIDNIGHT)).alias("micros")).first()

    assert row.micros == MIDNIGHT_MICROS


def test_a_naive_datetime_is_refused_rather_than_guessed_at():
    with pytest.raises(ValueError, match="naive"):
        timestamp_literal(datetime(2026, 9, 19))


def test_a_date_literal_holds_the_calendar_day_it_names(spark):
    row = spark.range(1).select(date_literal(date(2026, 9, 19)).alias("day")).first()

    assert row.day == date(2026, 9, 19)


def test_a_datetime_is_refused_where_a_day_is_meant():
    # A datetime is a date to Python, so it would pass the type check and be truncated to
    # its own local day: 23:00 at UTC-5 on the 18th is already the 19th in UTC.
    late_evening = datetime(2026, 9, 18, 23, 0, tzinfo=timezone(timedelta(hours=-5)))

    with pytest.raises(TypeError, match="datetime"):
        date_literal(late_evening)
