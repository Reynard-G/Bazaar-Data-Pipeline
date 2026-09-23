"""Delta-encoded order book depth (ADR-012).

A level row is written when a (product_id, side) book changes, not once per snapshot.
"""

from __future__ import annotations

from datetime import datetime

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from silver.timestamps import timestamp_literal

# An empty side is stored as one row at this level, with null price, amount and orders.
EMPTY_BOOK_LEVEL = -1

# buy_summary holds sell offers (the instant-buy side); sell_summary holds buy orders.
SIDE_SOURCES = (("SELL", "buy_summary"), ("BUY", "sell_summary"))


def _one_row_per_side(snapshots: DataFrame) -> DataFrame:
    stacked = F.array(
        *[F.struct(F.lit(side).alias("side"), F.col(column).alias("book")) for side, column in SIDE_SOURCES]
    )
    return snapshots.select(
        "source_timestamp", "product_id", F.explode(stacked).alias("s")
    ).select("source_timestamp", "product_id", "s.side", "s.book")


def encode_depth(snapshots: DataFrame) -> DataFrame:
    sides = _one_row_per_side(snapshots)
    history = Window.partitionBy("product_id", "side").orderBy("source_timestamp")

    marked = (
        sides.withColumn("hour", F.date_trunc("hour", F.col("source_timestamp")))
        .withColumn("previous_book", F.lag("book").over(history))
        .withColumn("previous_hour", F.lag("hour").over(history))
    )
    # Re-emitting every book at the top of the hour keeps each partition self-contained:
    # no validity interval spans an hour, so an hour rebuilds from its own bronze alone and
    # an as-of query never scans backwards. ADR-012 treats this as load-bearing.
    anchored = marked.withColumn(
        "is_anchor", F.col("previous_hour").isNull() | (F.col("previous_hour") != F.col("hour"))
    )
    changed = anchored.filter(F.col("is_anchor") | (F.col("book") != F.col("previous_book")))
    # An interval ends at the next surviving row, or at the end of its own hour, whichever
    # comes first. Clamping serves two purposes: a gap straddling an hour boundary would
    # otherwise carry the interval into the next partition, and an hour's last interval
    # would otherwise stay open, so its value would depend on whether the following hour
    # happened to be in the same batch and the partition would not rebuild identically.
    # least() skips nulls, so the last row of a batch closes at its hour end rather than
    # staying open, which is what makes valid_to non-nullable.
    hour_end = F.col("hour") + F.expr("INTERVAL 1 HOUR")
    closed = changed.withColumn(
        "valid_to", F.least(F.lead("source_timestamp").over(history), hour_end)
    )

    return closed.select(
        "product_id",
        "side",
        F.col("source_timestamp").alias("valid_from"),
        "valid_to",
        "is_anchor",
        # _outer keeps a row for an empty side, which posexplode would drop entirely.
        F.posexplode_outer("book").alias("depth_level", "entry"),
    ).select(
        "product_id",
        "side",
        F.coalesce(F.col("depth_level"), F.lit(EMPTY_BOOK_LEVEL)).alias("depth_level"),
        F.col("entry.pricePerUnit").alias("price_per_unit"),
        F.col("entry.amount").alias("amount"),
        F.col("entry.orders").alias("orders"),
        "valid_from",
        "valid_to",
        "is_anchor",
    )


def book_at(depth: DataFrame, when: datetime) -> DataFrame:
    """Every level valid at an instant, which is the full order book at that moment.

    Hour anchoring guarantees no interval crosses an hour, so the matching rows always sit
    in the partition covering `when` and this never scans backwards.
    """
    moment = timestamp_literal(when)
    return depth.filter((F.col("valid_from") <= moment) & (F.col("valid_to") > moment))
