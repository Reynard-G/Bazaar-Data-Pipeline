"""Quality checks over the silver tables.

Every check returns exception rows rather than raising. These conditions originate in a
third-party source that can and does emit odd books, so halting the batch would turn a data
quirk into an outage. Anomalies are recorded and the affected rows stay in the table,
flagged, for the gold layer to exclude deliberately.
"""

from __future__ import annotations

from datetime import date

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from silver.timestamps import date_literal

LEVEL_ORDER = "LEVEL_ORDER"
CROSSED_BOOK = "CROSSED_BOOK"
ZERO_VOLUME = "ZERO_VOLUME"


def _as_exceptions(
    rows: DataFrame, exception_type: str, batch_date: date, *details: str
) -> DataFrame:
    """One exception row per input row, carrying the named columns as JSON."""
    return rows.select(
        "product_id",
        date_literal(batch_date).alias("batch_date"),
        F.lit(exception_type).alias("exception_type"),
        F.to_json(F.struct(*details)).alias("details_json"),
    )


def _summarised(rows: DataFrame, keys: list[str], count_column: str) -> DataFrame:
    """A condition that persists across snapshots, reported once per key for the batch.

    Zero volume and an out-of-order book are states rather than events: the condition holds
    in every snapshot until the source changes, so one row per snapshot buries the signal.
    Emitting zero volume that way produced 31,367 rows for a real half hour, around 1.5M a
    day, against a useful signal of roughly 1,200 unmatched products.
    """
    return rows.groupBy(*keys).agg(
        F.count("*").alias(count_column),
        F.min("source_timestamp").alias("first_seen"),
        F.max("source_timestamp").alias("last_seen"),
    )


def _unordered_levels(quotes: DataFrame, side: str, column: str) -> DataFrame:
    return quotes.filter(F.col(column).isNotNull()).select(
        "product_id",
        "source_timestamp",
        F.lit(side).alias("side"),
        F.col(column).alias("depth_level"),
    )


def check_level_order(quotes: DataFrame, batch_date: date) -> DataFrame:
    """Books whose levels stop running the right way, summarised per product and side.

    encode_quotes decides this per row while the book is still an array, so this reads two
    integer columns rather than windowing the exploded depth table. The old form shuffled
    every level of every book, about 43M rows a day, to report a condition that has not yet
    occurred once.
    """
    unordered = _unordered_levels(quotes, "SELL", "sell_levels_unordered_at").unionByName(
        _unordered_levels(quotes, "BUY", "buy_levels_unordered_at")
    )
    return _as_exceptions(
        _summarised(unordered, ["product_id", "side", "depth_level"], "snapshots_unordered"),
        LEVEL_ORDER,
        batch_date,
        "side",
        "depth_level",
        "snapshots_unordered",
        "first_seen",
        "last_seen",
    )


def check_quotes(quotes: DataFrame, batch_date: date) -> DataFrame:
    """Quote-level anomalies: a crossed book, and a product with no orders at all."""
    crossed = _as_exceptions(
        quotes.filter("is_crossed"),
        CROSSED_BOOK,
        batch_date,
        "source_timestamp",
        "best_sell_price",
        "best_buy_price",
    )
    # Both sides empty, not one. A single empty side is ordinary for a thin product, and
    # flagging those would bury the genuinely untraded products in noise.
    untraded = quotes.filter(F.col("best_sell_price").isNull() & F.col("best_buy_price").isNull())
    zero_volume = _as_exceptions(
        _summarised(untraded, ["product_id"], "snapshots_untraded"),
        ZERO_VOLUME,
        batch_date,
        "snapshots_untraded",
        "first_seen",
        "last_seen",
    )
    return crossed.unionByName(zero_volume)
