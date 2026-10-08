"""Top-of-book quotes (one row per snapshot per product).

Relations carry staging's column names, sell_offers then buy_orders. That Hypixel's inverted
summary names map onto them correctly is checked from raw payloads in test_contracts.
"""

from tests.builders import at, collect, level, quick, snapshots

from silver.quotes import encode_quotes


def test_top_of_book_is_null_not_zero_when_a_side_is_empty(con):
    # Thin products come back with an empty side. A zero would read as a free item and
    # produce an infinite margin downstream.
    books = snapshots(con, [(at(0), "DIAMOND", [level(100.0, 5, 2)], [])])

    row = collect(encode_quotes(books))[0]

    assert row.best_sell_price == 100.0
    assert row.best_sell_amount == 5
    assert row.best_sell_orders == 2
    assert row.best_buy_price is None
    assert row.best_buy_amount is None
    assert row.best_buy_orders is None


def test_a_crossed_book_is_flagged_rather_than_reported_as_a_margin(con):
    # A best sell offer below the best buy order means the book is momentarily crossed,
    # usually mid-match or server lag. It is exactly where a naive flip finder reports an
    # enormous margin that was never executable.
    books = snapshots(con, [
        (at(0), "CROSSED", [level(90.0)], [level(100.0)]),
        (at(0), "NORMAL", [level(110.0)], [level(100.0)]),
    ])

    rows = {r.product_id: r for r in collect(encode_quotes(books))}

    assert rows["CROSSED"].is_crossed is True
    assert rows["NORMAL"].is_crossed is False


def test_spread_is_measured_from_top_of_book(con):
    # quick_status buyPrice and sellPrice are volume-weighted averages of the top 2% of
    # orders, not top of book, so the spread is derived from the summaries instead.
    books = snapshots(con, [(at(0), "DIAMOND", [level(110.0)], [level(100.0)])])

    row = collect(encode_quotes(books))[0]

    assert row.spread_raw == 10.0
    assert row.spread_pct == 0.1


def test_an_empty_side_yields_no_spread_and_is_not_crossed(con):
    books = snapshots(con, [(at(0), "THIN", [level(100.0)], [])])

    row = collect(encode_quotes(books))[0]

    assert row.spread_raw is None
    assert row.spread_pct is None
    assert row.is_crossed is False


def test_a_best_buy_order_priced_at_zero_gives_no_spread_percentage(con):
    # A percentage of a zero price has no value. DuckDB divides a double by zero to infinity,
    # which would rank first in any ordering by spread.
    books = snapshots(con, [(at(0), "FREE", [level(10.0)], [level(0.0)])])

    row = collect(encode_quotes(books))[0]

    assert row.spread_raw == 10.0
    assert row.spread_pct is None


def test_the_depth_at_which_a_book_stops_being_ordered_is_recorded(con):
    # Sell offers ascend with depth and buy orders descend. Monotonicity is a property of
    # the array, so it is decided per row.
    books = snapshots(con, [(
        at(0), "DIAMOND",
        [level(100.0), level(101.0), level(99.0)],
        [level(90.0), level(91.0)],
    )])

    row = collect(encode_quotes(books))[0]

    assert row.sell_levels_unordered_at == 2
    assert row.buy_levels_unordered_at == 1


def test_an_ordered_book_records_no_break(con):
    books = snapshots(con, [(
        at(0), "DIAMOND", [level(100.0), level(101.0)], [level(90.0), level(89.0)],
    )])

    row = collect(encode_quotes(books))[0]

    assert row.sell_levels_unordered_at is None
    assert row.buy_levels_unordered_at is None


def test_an_empty_side_cannot_be_out_of_order(con):
    books = snapshots(con, [(at(0), "DIAMOND", [], [level(90.0)])])

    row = collect(encode_quotes(books))[0]

    assert row.sell_levels_unordered_at is None
    assert row.buy_levels_unordered_at is None


def test_equal_prices_at_adjacent_levels_are_ordered(con):
    # Two orders resting at the same price is ordinary, not a defect, so monotonicity is
    # non-strict on both sides.
    books = snapshots(con, [(
        at(0), "DIAMOND", [level(100.0), level(100.0), level(101.0)], [level(90.0), level(90.0)],
    )])

    row = collect(encode_quotes(books))[0]

    assert row.sell_levels_unordered_at is None
    assert row.buy_levels_unordered_at is None


def test_a_missing_price_inside_a_book_is_an_ordering_defect(con):
    # A level with no price cannot be placed in the book at all. Treating it as ordered
    # would let it through silently, which is the one thing the exceptions table exists to
    # prevent.
    books = snapshots(con, [(
        at(0), "DIAMOND", [level(100.0), level(None), level(101.0)], [],
    )])

    row = collect(encode_quotes(books))[0]

    assert row.sell_levels_unordered_at == 1


def test_a_missing_price_on_the_last_sell_offer_is_an_ordering_defect(con):
    # Sorting moves a missing price to the end of an ascending book, so a null that is
    # already last survives the comparison with the sorted copy unless it is checked for.
    books = snapshots(con, [(
        at(0), "DIAMOND", [level(100.0), level(101.0), level(None)], [],
    )])

    row = collect(encode_quotes(books))[0]

    assert row.sell_levels_unordered_at == 2


def test_a_missing_price_on_the_best_buy_order_is_an_ordering_defect(con):
    # Buy orders descend, so the sorted copy puts a missing price first, where the best buy
    # order sits. Unflagged, the book would pass as merely empty on its buy side.
    books = snapshots(con, [(
        at(0), "DIAMOND", [], [level(None), level(91.0), level(90.0)],
    )])

    row = collect(encode_quotes(books))[0]

    assert row.best_buy_price is None
    assert row.buy_levels_unordered_at == 0


def test_a_single_level_with_no_price_is_an_ordering_defect(con):
    # One priced level cannot be out of order with itself, but one unpriced level is still
    # a level that cannot be placed.
    books = snapshots(con, [(at(0), "DIAMOND", [level(None)], [])])

    row = collect(encode_quotes(books))[0]

    assert row.sell_levels_unordered_at == 0


def test_a_side_missing_from_the_payload_is_an_ordering_defect(con):
    # An absent summary is not an empty one: Hypixel sends [] for a side with no orders.
    # Read as empty, a payload that lost a side would pass as a thin product.
    books = snapshots(con, [(at(0), "DIAMOND", None, [level(90.0)])])

    row = collect(encode_quotes(books))[0]

    assert row.best_sell_price is None
    assert row.sell_levels_unordered_at == 0
    assert row.buy_levels_unordered_at is None


def test_quick_status_volumes_keep_hypixels_names(con):
    # Hypixel names each side for the taker: buy is the sell-offer side, the one
    # best_sell_* reads.
    books = snapshots(con, [(
        at(0), "DIAMOND", [level(110.0)], [level(100.0)],
        quick(buy=(700, 12, 3_000_000_000), sell=(900, 30, 5_000)),
    )])

    row = collect(encode_quotes(books))[0]

    assert (row.quick_buy_volume, row.quick_buy_orders, row.quick_buy_moving_week) == (
        700, 12, 3_000_000_000,
    )
    assert (row.quick_sell_volume, row.quick_sell_orders, row.quick_sell_moving_week) == (
        900, 30, 5_000,
    )


def test_a_snapshot_without_quick_status_has_null_volumes_not_zero(con):
    books = snapshots(con, [(at(0), "DIAMOND", [level(110.0)], [level(100.0)])])

    row = collect(encode_quotes(books))[0]

    assert row.quick_buy_moving_week is None
    assert row.quick_sell_volume is None
