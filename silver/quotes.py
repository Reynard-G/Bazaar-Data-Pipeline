"""Top-of-book quotes: one row per (snapshot, product).

The head of the sell offers is the best sell price, and the head of the buy orders the best
buy price.

The quick_* columns carry quick_status's volumes under Hypixel's own names, so each maps to
one source field. Hypixel names a side for the taker: quick_buy_* describes the sell offers
that best_sell_* reads, and quick_buy_moving_week counts the week's instant buys.
"""

from __future__ import annotations

from duckdb import DuckDBPyRelation

BOOK_COLUMNS = ("source_timestamp", "product_id", "sell_offers", "buy_orders", "quick_status")


def _first_unordered_level(book: str, ascending: bool) -> str:
    """The lowest depth at which this book stops running the right way, or null.

    Sell offers ascend with depth and buy orders descend. Monotonicity is a property of the
    array, so it is decided per row, by comparing the book against its own sorted copy.
    Locating the offending level needs a scan of the array, so that only runs for a book
    already known to be broken.

    A level with no price cannot be placed in the book at all, and is reported at its own
    depth. The comparison treats two missing prices as equal, and sorting moves them to one
    end of the book, the last sell offer or the best buy order, so a null already sitting
    there compares as ordered. Any run of nulls that survives the comparison reaches that
    end, so the one level there settles it.

    A side absent from the payload is reported at depth 0. Hypixel sends an empty list for
    a side without orders, so an absent one is a defect, not a thin market.
    """
    prices = f"{book}_prices"
    end = f"{prices}[len({prices})]" if ascending else f"{prices}[1]"
    in_order = f"list_sort({prices}, 'ASC', 'NULLS LAST')"
    if not ascending:
        in_order = f"list_reverse({in_order})"
    misplaced = "<" if ascending else ">"
    return f"""CASE
      WHEN {book} IS NULL THEN 0
      WHEN {end} IS NOT NULL AND {in_order} IS NOT DISTINCT FROM {prices} THEN NULL
      ELSE (list_filter(
        range(1, len({prices}) + 1),
        lambda i: {prices}[i] IS NULL OR {prices}[i] {misplaced} {prices}[i - 1]
      )[1] - 1)::INTEGER
    END"""


def encode_quotes(books: DuckDBPyRelation) -> DuckDBPyRelation:
    """One quote per book. Any column of books beyond BOOK_COLUMNS, such as staging's
    object_key, is carried through after the quote columns."""
    passed_through = ", ".join(BOOK_COLUMNS + ("sell_offers_prices", "buy_orders_prices"))
    return books.query("books", f"""
        WITH priced AS (
          SELECT
            *,
            list_transform(sell_offers, lambda level: level.pricePerUnit) AS sell_offers_prices,
            list_transform(buy_orders, lambda level: level.pricePerUnit) AS buy_orders_prices
          FROM books
        )
        SELECT
          source_timestamp,
          product_id,
          -- An empty side gives null, never zero: a zero price would read as a free item and
          -- an infinite margin downstream.
          sell_offers[1].pricePerUnit AS best_sell_price,
          sell_offers[1].amount AS best_sell_amount,
          sell_offers[1].orders AS best_sell_orders,
          buy_orders[1].pricePerUnit AS best_buy_price,
          buy_orders[1].amount AS best_buy_amount,
          buy_orders[1].orders AS best_buy_orders,
          -- A side with no orders cannot cross, so an absent price is false, not unknown.
          coalesce(sell_offers[1].pricePerUnit < buy_orders[1].pricePerUnit, false) AS is_crossed,
          {_first_unordered_level("sell_offers", ascending=True)} AS sell_levels_unordered_at,
          {_first_unordered_level("buy_orders", ascending=False)} AS buy_levels_unordered_at,
          sell_offers[1].pricePerUnit - buy_orders[1].pricePerUnit AS spread_raw,
          -- DuckDB divides a double by zero to infinity, not null.
          (sell_offers[1].pricePerUnit - buy_orders[1].pricePerUnit)
            / nullif(buy_orders[1].pricePerUnit, 0) AS spread_pct,
          quick_status.buyVolume AS quick_buy_volume,
          quick_status.buyOrders AS quick_buy_orders,
          quick_status.buyMovingWeek AS quick_buy_moving_week,
          quick_status.sellVolume AS quick_sell_volume,
          quick_status.sellOrders AS quick_sell_orders,
          quick_status.sellMovingWeek AS quick_sell_moving_week,
          * EXCLUDE ({passed_through})
        FROM priced
    """)
