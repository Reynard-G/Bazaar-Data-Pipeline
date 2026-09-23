"""Timestamp literals: the same instant whatever zone the host is on."""

from datetime import datetime, timezone

import pytest
from pyspark.sql import functions as F

from silver.timestamps import timestamp_literal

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
