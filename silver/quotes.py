"""Top-of-book quotes: one row per (snapshot, product).

buy_summary holds sell offers, the side you instantly buy from, so its head is the best
sell price. sell_summary holds buy orders, so its head is the best buy price.

The quick_* columns carry quick_status under Hypixel's own names, so each maps one to one
to the source field and to Coflnet's. That makes quick_buy_* the buy_summary side, the same
sell offers best_sell_* reads.
"""

from __future__ import annotations

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F


def _head(book: str, field: str) -> Column:
    """Top of book, or null when the side is empty. Never zero: a zero price would read as
    a free item and produce an infinite margin downstream."""
    return F.element_at(F.col(book), 1).getField(field)


def _quick(field: str) -> Column:
    return F.col("quick_status").getField(field)


def _quick_price(side: str) -> Column:
    """quick_status reports 0.0 as the price of a side with no orders. Null instead, for the
    same reason top of book is never zero."""
    return F.when(_quick(f"{side}Orders") > 0, _quick(f"{side}Price"))


def _first_unordered_level(book: str, ascending: bool) -> Column:
    """The lowest depth at which this book stops running the right way, or null.

    Sell offers ascend with depth and buy orders descend. Monotonicity is a property of the
    array, so it is decided per row: windowing the exploded depth table learns the same
    thing by shuffling every level of every book, which is ~43M rows a day to report on a
    condition that has never yet occurred.

    Ordering is decided by comparing the book against its own sorted copy, which is one
    pass and no intermediate array. Locating the offending level needs a scan, so that is
    deferred to the branch that only runs when a book is already known to be broken: the
    array is otherwise read about thirty times per side, measured at 10.6s against 0.8s
    over 120k books. A missing price sorts to the end and so reads as out of order, which
    is the wanted answer; a level with no price cannot be placed in the book at all.
    """
    prices = F.transform(F.col(book), lambda level: level["pricePerUnit"])
    in_order = F.array_sort(prices) if ascending else F.reverse(F.array_sort(prices))

    def breaks_at(position: Column) -> Column:
        current, previous = F.get(prices, position), F.get(prices, position - 1)
        misplaced = current < previous if ascending else current > previous
        return current.isNull() | previous.isNull() | misplaced

    # An empty or single-level side yields an empty sequence, and one level cannot be out
    # of order with itself.
    positions = F.sequence(F.lit(1), F.size(prices) - 1)
    return F.when(in_order == prices, F.lit(None).cast("int")).otherwise(
        F.get(F.filter(positions, breaks_at), 0)
    )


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
        best_sell.alias("best_sell_price"),
        _head("buy_summary", "amount").alias("best_sell_amount"),
        _head("buy_summary", "orders").alias("best_sell_orders"),
        best_buy.alias("best_buy_price"),
        _head("sell_summary", "amount").alias("best_buy_amount"),
        _head("sell_summary", "orders").alias("best_buy_orders"),
        crossed.alias("is_crossed"),
        _first_unordered_level("buy_summary", ascending=True).alias("sell_levels_unordered_at"),
        _first_unordered_level("sell_summary", ascending=False).alias("buy_levels_unordered_at"),
        spread_raw.alias("spread_raw"),
        (spread_raw / best_buy).alias("spread_pct"),
        _quick_price("buy").alias("quick_buy_price"),
        _quick("buyVolume").alias("quick_buy_volume"),
        _quick("buyOrders").alias("quick_buy_orders"),
        _quick("buyMovingWeek").alias("quick_buy_moving_week"),
        _quick_price("sell").alias("quick_sell_price"),
        _quick("sellVolume").alias("quick_sell_volume"),
        _quick("sellOrders").alias("quick_sell_orders"),
        _quick("sellMovingWeek").alias("quick_sell_moving_week"),
    )
