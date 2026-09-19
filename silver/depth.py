"""Delta-encoded order book depth (ADR-012).

A level row is written when a (product_id, side) book changes, not once per snapshot.
"""

from __future__ import annotations

from datetime import datetime

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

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
        .withColumn("previous_hour", F.lag(F.date_trunc("hour", F.col("source_timestamp"))).over(history))
    )
    # Re-emitting every book at the top of the hour keeps each partition self-contained:
    # no validity interval spans an hour, so an hour rebuilds from its own bronze alone and
    # an as-of query never scans backwards. ADR-012 treats this as load-bearing.
    anchored = marked.withColumn(
        "is_anchor", F.col("previous_hour").isNull() | (F.col("previous_hour") != F.col("hour"))
    )
    changed = anchored.filter(F.col("is_anchor") | (F.col("book") != F.col("previous_book")))
    # An interval ends where the next surviving row begins, so this leads over the changes
    # that remain, not over every snapshot. When a gap straddles an hour boundary the next
    # change lands in the following partition, so the interval is clamped to its own hour
    # end. least() would swallow the null and return the hour end for the final row, hence
    # the explicit branch: no next observation means the interval is still open.
    next_observation = F.lead("source_timestamp").over(history)
    hour_end = F.col("hour") + F.expr("INTERVAL 1 HOUR")
    closed = changed.withColumn("next_observation", next_observation).withColumn(
        "valid_to",
        F.when(F.col("next_observation").isNull(), F.lit(None).cast("timestamp")).otherwise(
            F.least(F.col("next_observation"), hour_end)
        ),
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
    moment = F.lit(when).cast("timestamp")
    return depth.filter(
        (F.col("valid_from") <= moment) & (F.col("valid_to").isNull() | (F.col("valid_to") > moment))
    )
