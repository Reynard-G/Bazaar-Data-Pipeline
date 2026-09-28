"""Top-of-book quotes: one row per (snapshot, product).

The head of the sell offers is the best sell price, and the head of the buy orders the best
buy price.

The quick_* columns carry quick_status's volumes under Hypixel's own names, so each maps to
one source field. Hypixel names a side for the taker: quick_buy_* describes the sell offers
that best_sell_* reads, and quick_buy_moving_week counts the week's instant buys.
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
    over 120k books.

    A level with no price cannot be placed in the book at all, and is reported at its own
    depth. The comparison treats two missing prices as equal, and sorting moves them to one
    end of the book, the last sell offer or the best buy order, so a null already sitting
    there compares as ordered. Any run of nulls that survives the comparison reaches that
    end, so the one level there settles it: checking every level for a price instead made
    this 30% slower over 400k books.
    """
    prices = F.transform(F.col(book), lambda level: level["pricePerUnit"])
    in_order = F.array_sort(prices) if ascending else F.reverse(F.array_sort(prices))
    end = F.size(F.col(book)) - 1 if ascending else F.lit(0)
    end_unpriced = (F.size(F.col(book)) > 0) & F.get(F.col(book), end)["pricePerUnit"].isNull()

    def breaks_at(position: Column) -> Column:
        current, previous = F.get(prices, position), F.get(prices, position - 1)
        misplaced = current < previous if ascending else current > previous
        return current.isNull() | misplaced

    # The top level has nothing above it, so misplaced is null there and only a missing
    # price can break the book at that depth.
    positions = F.sequence(F.lit(0), F.size(prices) - 1)
    return F.when(~end_unpriced & (in_order == prices), F.lit(None).cast("int")).otherwise(
        F.get(F.filter(positions, breaks_at), 0)
    )


def encode_quotes(snapshots: DataFrame) -> DataFrame:
    best_sell = _head("sell_offers", "pricePerUnit")
    best_buy = _head("buy_orders", "pricePerUnit")
    # A side with no orders cannot cross, so an absent price is false rather than unknown.
    crossed = F.coalesce(best_sell < best_buy, F.lit(False))
    # Null rather than zero when either side is empty: there is no spread to report, and
    # arithmetic on nulls already propagates that.
    spread_raw = best_sell - best_buy

    return snapshots.select(
        "source_timestamp",
        "product_id",
        best_sell.alias("best_sell_price"),
        _head("sell_offers", "amount").alias("best_sell_amount"),
        _head("sell_offers", "orders").alias("best_sell_orders"),
        best_buy.alias("best_buy_price"),
        _head("buy_orders", "amount").alias("best_buy_amount"),
        _head("buy_orders", "orders").alias("best_buy_orders"),
        crossed.alias("is_crossed"),
        _first_unordered_level("sell_offers", ascending=True).alias("sell_levels_unordered_at"),
        _first_unordered_level("buy_orders", ascending=False).alias("buy_levels_unordered_at"),
        spread_raw.alias("spread_raw"),
        (spread_raw / best_buy).alias("spread_pct"),
        _quick("buyVolume").alias("quick_buy_volume"),
        _quick("buyOrders").alias("quick_buy_orders"),
        _quick("buyMovingWeek").alias("quick_buy_moving_week"),
        _quick("sellVolume").alias("quick_sell_volume"),
        _quick("sellOrders").alias("quick_sell_orders"),
        _quick("sellMovingWeek").alias("quick_sell_moving_week"),
    )
