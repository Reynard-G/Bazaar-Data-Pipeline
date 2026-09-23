"""Top-of-book quotes (one row per snapshot per product).

The summary names are inverted relative to intuition: buy_summary holds sell offers, the
side you instantly buy from, and sell_summary holds buy orders. Every assertion here is
written against that mapping rather than the field name.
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


def test_quick_status_is_carried_under_hypixels_own_names(spark):
    # The names follow the source so they map one to one to quick_status and to Coflnet,
    # which makes quick_buy_* the buy_summary side: the sell offers best_sell_* reads.
    frame = snapshots(spark, [(
        at(0), "DIAMOND", [level(110.0)], [level(100.0)],
        quick(buy=(111.5, 500, 3, 70_000), sell=(99.5, 400, 2, 60_000)),
    )])

    row = encode_quotes(frame).collect()[0]

    assert (row.quick_buy_price, row.quick_buy_volume, row.quick_buy_orders) == (111.5, 500, 3)
    assert row.quick_buy_moving_week == 70_000
    assert (row.quick_sell_price, row.quick_sell_volume, row.quick_sell_orders) == (99.5, 400, 2)
    assert row.quick_sell_moving_week == 60_000


def test_a_side_with_no_orders_has_no_quick_price_rather_than_zero(spark):
    # quick_status reports 0.0 for an empty side. Kept, it reads as a free item. The counts
    # stay: zero orders is a real zero, and a week of trades outlives the book emptying.
    frame = snapshots(spark, [(
        at(0), "THIN", [], [level(100.0)],
        quick(buy=(0.0, 0, 0, 1_000), sell=(99.5, 400, 2, 60_000)),
    )])

    row = encode_quotes(frame).collect()[0]

    assert row.quick_buy_price is None
    assert (row.quick_buy_volume, row.quick_buy_orders, row.quick_buy_moving_week) == (0, 0, 1_000)
    assert row.quick_sell_price == 99.5
