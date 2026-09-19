"""Quality checks over the silver tables.

Every check returns exception rows rather than raising. These conditions originate in a
third-party source that can and does emit odd books, so halting the batch would turn a data
quirk into an outage. Anomalies are recorded and the affected rows stay in the table,
flagged, for the gold layer to exclude deliberately.
"""

from __future__ import annotations

from datetime import datetime

from pyspark.sql import Column, DataFrame, Window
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


def check_level_order(depth: DataFrame, detected_at: datetime) -> DataFrame:
    """Sell offers must ascend with depth and buy orders must descend.

    Empty sides carry a single depth_level of -1 and are skipped: one level cannot be out
    of order with itself.
    """
    book = Window.partitionBy("product_id", "side", "valid_from").orderBy("depth_level")
    previous_price = F.lag("price_per_unit").over(book)

    ascending_side = F.col("side") == "SELL"
    out_of_order = F.when(ascending_side, F.col("price_per_unit") < previous_price).otherwise(
        F.col("price_per_unit") > previous_price
    )

    offenders = (
        depth.filter(F.col("depth_level") >= 0)
        .withColumn("previous_price", previous_price)
        .withColumn("out_of_order", out_of_order)
        .filter("out_of_order")
    )
    return _as_exceptions(
        offenders,
        LEVEL_ORDER,
        detected_at,
        F.to_json(F.struct("side", "depth_level", "price_per_unit", "previous_price")),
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
