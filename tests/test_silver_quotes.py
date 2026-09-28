"""Top-of-book quotes (one row per snapshot per product).

Frames carry staging's column names, sell_offers then buy_orders. That Hypixel's inverted
summary names map onto them correctly is checked from raw payloads in test_contracts.
"""

from tests.builders import at, level, quick, snapshots

from silver.quotes import encode_quotes


def test_top_of_book_is_null_not_zero_when_a_side_is_empty(spark):
    # Thin products come back with an empty side. A zero would read as a free item and
    # produce an infinite margin downstream.
    frame = snapshots(spark, [(at(0), "DIAMOND", [level(100.0, 5, 2)], [])])

    row = encode_quotes(frame).collect()[0]

    assert row.best_sell_price == 100.0
    assert row.best_sell_amount == 5
    assert row.best_sell_orders == 2
    assert row.best_buy_price is None
    assert row.best_buy_amount is None
    assert row.best_buy_orders is None


def test_a_crossed_book_is_flagged_rather_than_reported_as_a_margin(spark):
    # A best sell offer below the best buy order means the book is momentarily crossed,
    # usually mid-match or server lag. It is exactly where a naive flip finder reports an
    # enormous margin that was never executable.
    frame = snapshots(spark, [
        (at(0), "CROSSED", [level(90.0)], [level(100.0)]),
        (at(0), "NORMAL", [level(110.0)], [level(100.0)]),
    ])

    rows = {r.product_id: r for r in encode_quotes(frame).collect()}

    assert rows["CROSSED"].is_crossed is True
    assert rows["NORMAL"].is_crossed is False


def test_spread_is_measured_from_top_of_book(spark):
    # quick_status buyPrice and sellPrice are volume-weighted averages of the top 2% of
    # orders, not top of book, so the spread is derived from the summaries instead.
    frame = snapshots(spark, [(at(0), "DIAMOND", [level(110.0)], [level(100.0)])])

    row = encode_quotes(frame).collect()[0]

    assert row.spread_raw == 10.0
    assert row.spread_pct == 0.1


def test_an_empty_side_yields_no_spread_and_is_not_crossed(spark):
    frame = snapshots(spark, [(at(0), "THIN", [level(100.0)], [])])

    row = encode_quotes(frame).collect()[0]

    assert row.spread_raw is None
    assert row.spread_pct is None
    assert row.is_crossed is False


def test_the_depth_at_which_a_book_stops_being_ordered_is_recorded(spark):
    # Sell offers ascend with depth and buy orders descend. Monotonicity is a property of
    # the array, so it is tested per row here rather than by windowing the exploded depth
    # table, which shuffles every level of every book to learn the same thing.
    frame = snapshots(spark, [(
        at(0), "DIAMOND",
        [level(100.0), level(101.0), level(99.0)],
        [level(90.0), level(91.0)],
    )])

    row = encode_quotes(frame).collect()[0]

    assert row.sell_levels_unordered_at == 2
    assert row.buy_levels_unordered_at == 1


def test_an_ordered_book_records_no_break(spark):
    frame = snapshots(spark, [(
        at(0), "DIAMOND", [level(100.0), level(101.0)], [level(90.0), level(89.0)],
    )])

    row = encode_quotes(frame).collect()[0]

    assert row.sell_levels_unordered_at is None
    assert row.buy_levels_unordered_at is None


def test_an_empty_side_cannot_be_out_of_order(spark):
    frame = snapshots(spark, [(at(0), "DIAMOND", [], [level(90.0)])])

    row = encode_quotes(frame).collect()[0]

    assert row.sell_levels_unordered_at is None
    assert row.buy_levels_unordered_at is None


def test_equal_prices_at_adjacent_levels_are_ordered(spark):
    # Two orders resting at the same price is ordinary, not a defect, so monotonicity is
    # non-strict on both sides.
    frame = snapshots(spark, [(
        at(0), "DIAMOND", [level(100.0), level(100.0), level(101.0)], [level(90.0), level(90.0)],
    )])

    row = encode_quotes(frame).collect()[0]

    assert row.sell_levels_unordered_at is None
    assert row.buy_levels_unordered_at is None


def test_a_missing_price_inside_a_book_is_an_ordering_defect(spark):
    # A level with no price cannot be placed in the book at all. Treating it as ordered
    # would let it through silently, which is the one thing the exceptions table exists to
    # prevent.
    frame = snapshots(spark, [(
        at(0), "DIAMOND", [level(100.0), level(None), level(101.0)], [],
    )])

    row = encode_quotes(frame).collect()[0]

    assert row.sell_levels_unordered_at == 1


def test_a_missing_price_on_the_last_sell_offer_is_an_ordering_defect(spark):
    # Sorting moves a missing price to the end of an ascending book, so a null that is
    # already last survives the comparison with the sorted copy unless it is checked for.
    frame = snapshots(spark, [(
        at(0), "DIAMOND", [level(100.0), level(101.0), level(None)], [],
    )])

    row = encode_quotes(frame).collect()[0]

    assert row.sell_levels_unordered_at == 2


def test_a_missing_price_on_the_best_buy_order_is_an_ordering_defect(spark):
    # Buy orders descend, so the sorted copy puts a missing price first, where the best buy
    # order sits. Unflagged, the book would pass as merely empty on its buy side.
    frame = snapshots(spark, [(
        at(0), "DIAMOND", [], [level(None), level(91.0), level(90.0)],
    )])

    row = encode_quotes(frame).collect()[0]

    assert row.best_buy_price is None
    assert row.buy_levels_unordered_at == 0


def test_a_single_level_with_no_price_is_an_ordering_defect(spark):
    # One priced level cannot be out of order with itself, but one unpriced level is still
    # a level that cannot be placed.
    frame = snapshots(spark, [(at(0), "DIAMOND", [level(None)], [])])

    row = encode_quotes(frame).collect()[0]

    assert row.sell_levels_unordered_at == 0


def test_quick_status_volumes_keep_hypixels_names(spark):
    # Hypixel names each side for the taker: buy is the sell-offer side, the one
    # best_sell_* reads.
    frame = snapshots(spark, [(
        at(0), "DIAMOND", [level(110.0)], [level(100.0)],
        quick(buy=(700, 12, 3_000_000_000), sell=(900, 30, 5_000)),
    )])

    row = encode_quotes(frame).collect()[0]

    assert (row.quick_buy_volume, row.quick_buy_orders, row.quick_buy_moving_week) == (
        700, 12, 3_000_000_000,
    )
    assert (row.quick_sell_volume, row.quick_sell_orders, row.quick_sell_moving_week) == (
        900, 30, 5_000,
    )


def test_a_snapshot_without_quick_status_has_null_volumes_not_zero(spark):
    frame = snapshots(spark, [(at(0), "DIAMOND", [level(110.0)], [level(100.0)])])

    row = encode_quotes(frame).collect()[0]

    assert row.quick_buy_moving_week is None
    assert row.quick_sell_volume is None
