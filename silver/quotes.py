"""Top-of-book quotes: one row per (snapshot, product).

buy_summary holds sell offers, the side you instantly buy from, so its head is the best
sell price. sell_summary holds buy orders, so its head is the best buy price.
"""

from __future__ import annotations

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F


def _head(book: str, field: str) -> Column:
    """Top of book, or null when the side is empty. Never zero: a zero price would read as
    a free item and produce an infinite margin downstream."""
    return F.element_at(F.col(book), 1).getField(field)


def encode_quotes(snapshots: DataFrame) -> DataFrame:
    best_sell = _head("buy_summary", "pricePerUnit")
    best_buy = _head("sell_summary", "pricePerUnit")
    # A side with no orders cannot cross, so an absent price is false rather than unknown.
    crossed = F.coalesce(best_sell < best_buy, F.lit(False))
    # Null rather than zero when either side is empty: there is no spread to report, and
    # arithmetic on nulls already propagates that.
    spread_raw = best_sell - best_buy

    return snapshots.select(
        "source_timestamp",
        "product_id",
        _head("buy_summary", "pricePerUnit").alias("best_sell_price"),
        _head("buy_summary", "amount").alias("best_sell_amount"),
        _head("buy_summary", "orders").alias("best_sell_orders"),
        _head("sell_summary", "pricePerUnit").alias("best_buy_price"),
        _head("sell_summary", "amount").alias("best_buy_amount"),
        _head("sell_summary", "orders").alias("best_buy_orders"),
        crossed.alias("is_crossed"),
        spread_raw.alias("spread_raw"),
        (spread_raw / best_buy).alias("spread_pct"),
    )
