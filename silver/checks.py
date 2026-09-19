"""Quality checks over the silver tables.

Every check returns exception rows rather than raising. These conditions originate in a
third-party source that can and does emit odd books, so halting the batch would turn a data
quirk into an outage. Anomalies are recorded and the affected rows stay in the table,
flagged, for the gold layer to exclude deliberately.
"""

from __future__ import annotations

from datetime import datetime

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

LEVEL_ORDER = "LEVEL_ORDER"
CROSSED_BOOK = "CROSSED_BOOK"
ZERO_VOLUME = "ZERO_VOLUME"

EXCEPTION_COLUMNS = ("product_id", "detected_at", "exception_type", "details_json")


def _as_exceptions(
    frame: DataFrame, exception_type: str, detected_at: datetime, details: Column
) -> DataFrame:
    return frame.select(
        "product_id",
        F.lit(detected_at).cast("timestamp").alias("detected_at"),
        F.lit(exception_type).alias("exception_type"),
        details.alias("details_json"),
    ).distinct()


# Which side of the book each quotes column describes. buy_summary holds sell offers, so
# its ordering column is the SELL side, matching how encode_depth labels the same rows.
UNORDERED_SIDES = (("SELL", "sell_levels_unordered_at"), ("BUY", "buy_levels_unordered_at"))


def check_level_order(quotes: DataFrame, detected_at: datetime) -> DataFrame:
    """Books whose levels stop running the right way, summarised per product and side.

    encode_quotes decides this per row while the book is still an array, so this reads two
    integer columns rather than windowing the exploded depth table. The old form shuffled
    every level of every book, about 43M rows a day, to report a condition that has not yet
    occurred once.

    Like zero volume, an out-of-order book is a state rather than an event: the defect
    persists across every snapshot until the source corrects it, so it is counted once per
    product and side instead of once per snapshot.
    """
    unordered = None
    for side, column in UNORDERED_SIDES:
        rows = quotes.filter(F.col(column).isNotNull()).select(
            "product_id",
            "source_timestamp",
            F.lit(side).alias("side"),
            F.col(column).alias("depth_level"),
        )
        unordered = rows if unordered is None else unordered.unionByName(rows)

    return (
        unordered.groupBy("product_id", "side", "depth_level")
        .agg(
            F.count("*").alias("snapshots_unordered"),
            F.min("source_timestamp").alias("first_seen"),
            F.max("source_timestamp").alias("last_seen"),
        )
        .select(
            "product_id",
            F.lit(detected_at).cast("timestamp").alias("detected_at"),
            F.lit(LEVEL_ORDER).alias("exception_type"),
            F.to_json(
                F.struct(
                    "side", "depth_level", "snapshots_unordered", "first_seen", "last_seen"
                )
            ).alias("details_json"),
        )
    )


def check_quotes(quotes: DataFrame, detected_at: datetime) -> DataFrame:
    """Quote-level anomalies: a crossed book, and a product with no orders at all."""
    crossed = _as_exceptions(
        quotes.filter("is_crossed"),
        CROSSED_BOOK,
        detected_at,
        F.to_json(F.struct("source_timestamp", "best_sell_price", "best_buy_price")),
    )
    # Both sides empty, not one. A single empty side is ordinary for a thin product, and
    # flagging those would bury the genuinely untraded products in noise.
    #
    # Zero volume is a state rather than an event, so it is summarised once per product for
    # the batch. Emitting it per snapshot produced 31,367 rows for a real half hour, around
    # 1.5M a day, against a useful signal of roughly 1,200 unmatched products.
    untraded = (
        quotes.filter(F.col("best_sell_price").isNull() & F.col("best_buy_price").isNull())
        .groupBy("product_id")
        .agg(
            F.count("*").alias("snapshots_untraded"),
            F.min("source_timestamp").alias("first_seen"),
            F.max("source_timestamp").alias("last_seen"),
        )
        .select(
            "product_id",
            F.lit(detected_at).cast("timestamp").alias("detected_at"),
            F.lit(ZERO_VOLUME).alias("exception_type"),
            F.to_json(F.struct("snapshots_untraded", "first_seen", "last_seen")).alias(
                "details_json"
            ),
        )
    )
    return crossed.unionByName(untraded)
