"""Delta-encoded order book depth (ADR-012).

The input frame is one row per (snapshot, product) carrying both raw summaries, which is
the shape bronze unnests to. The output is one row per level per validity interval.
"""

from datetime import datetime, timezone

from silver.depth import book_at, encode_depth

# Naive datetimes throughout: conftest pins both the JVM and Python to UTC, so these are
# UTC wall times and survive a Spark round trip unchanged.
HOUR = datetime(2026, 9, 18, 10, 0, 0)
HOUR_END = datetime(2026, 9, 18, 11, 0, 0)


def at(second: int) -> datetime:
    return HOUR.replace(second=second % 60, minute=second // 60)


def t(hour: int, minute: int, second: int) -> datetime:
    return datetime(2026, 9, 18, hour, minute, second)


def level(price: float, amount: int = 10, orders: int = 1) -> tuple:
    return (price, amount, orders)


def snapshots(spark, rows):
    """rows: (source_timestamp, product_id, buy_levels, sell_levels)."""
    return spark.createDataFrame(
        rows,
        "source_timestamp timestamp, product_id string, "
        "buy_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>, "
        "sell_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>",
    )


def test_an_unchanged_book_is_stored_once_not_once_per_snapshot(spark):
    # buy_summary holds sell offers, so it lands on side SELL. See test_side_naming below.
    book = [level(100.0)]
    frame = snapshots(spark, [
        (at(0), "DIAMOND", book, [level(90.0)]),
        (at(20), "DIAMOND", book, [level(90.0)]),
        (at(40), "DIAMOND", book, [level(90.0)]),
    ])

    sell_rows = [r for r in encode_depth(frame).collect() if r.side == "SELL"]

    assert len(sell_rows) == 1
    assert sell_rows[0].valid_from == at(0)


def test_an_interval_is_closed_when_the_book_changes(spark):
    frame = snapshots(spark, [
        (at(0), "DIAMOND", [level(100.0)], []),
        (at(20), "DIAMOND", [level(100.0)], []),
        (at(40), "DIAMOND", [level(101.0)], []),
    ])

    sell_rows = sorted(
        (r for r in encode_depth(frame).collect() if r.side == "SELL"),
        key=lambda r: r.valid_from,
    )

    assert [(r.valid_from, r.valid_to) for r in sell_rows] == [(at(0), at(40)), (at(40), HOUR_END)]


def test_every_book_is_re_emitted_at_the_start_of_each_hour(spark):
    unchanged = [level(100.0)]
    frame = snapshots(spark, [
        (t(10, 59, 40), "DIAMOND", unchanged, []),
        (t(11, 0, 0), "DIAMOND", unchanged, []),
        (t(11, 0, 20), "DIAMOND", [level(101.0)], []),
    ])

    sell_rows = sorted(
        (r for r in encode_depth(frame).collect() if r.side == "SELL"),
        key=lambda r: r.valid_from,
    )

    assert [(r.valid_from, r.is_anchor) for r in sell_rows] == [
        (t(10, 59, 40), True),
        (t(11, 0, 0), True),
        (t(11, 0, 20), False),
    ]


def test_an_empty_book_is_recorded_explicitly_not_as_missing_rows(spark):
    # Absence of rows must never mean "empty", or it becomes indistinguishable from
    # "this partition was never built".
    frame = snapshots(spark, [(at(0), "DIAMOND", [], [level(90.0)])])

    sell_rows = [r for r in encode_depth(frame).collect() if r.side == "SELL"]

    assert len(sell_rows) == 1
    assert sell_rows[0].depth_level == -1
    assert sell_rows[0].price_per_unit is None
    assert sell_rows[0].amount is None


def test_reconstructing_at_any_snapshot_returns_the_original_book(spark):
    """The property the definition of done rests on: delta encoding must lose nothing.

    Covers an unchanged side, a changed side, a side that grows, a side that reverts to an
    earlier value, and a permanently empty side.
    """
    history = [
        (at(0), "DIAMOND", [level(100.0)], [level(90.0)]),
        (at(20), "DIAMOND", [level(100.0)], [level(91.0)]),
        (at(40), "DIAMOND", [level(100.0), level(101.0)], [level(91.0)]),
        (at(60), "DIAMOND", [level(100.0)], [level(91.0)]),
        (at(0), "EMERALD", [], [level(5.0, amount=3)]),
        (at(20), "EMERALD", [], [level(5.0, amount=3)]),
        (at(40), "EMERALD", [], [level(6.0, amount=3)]),
        (at(60), "EMERALD", [], [level(6.0, amount=3)]),
    ]
    depth = encode_depth(snapshots(spark, history)).cache()

    for source_timestamp, product_id, buy_levels, sell_levels in history:
        rows = [r for r in book_at(depth, source_timestamp.replace(tzinfo=timezone.utc)).collect() if r.product_id == product_id]
        rebuilt = {
            side: [
                (r.price_per_unit, r.amount, r.orders)
                for r in sorted((x for x in rows if x.side == side), key=lambda x: x.depth_level)
                if r.depth_level >= 0
            ]
            for side in ("SELL", "BUY")
        }
        assert rebuilt == {"SELL": buy_levels, "BUY": sell_levels}, (
            f"{product_id} at {source_timestamp}"
        )


def test_no_interval_crosses_an_hour_boundary_when_snapshots_are_missing(spark):
    """A gap straddling the boundary must not carry an interval into the next partition.

    Measured on live data, gaps cluster at :41 of minute 59, so this is the common case
    rather than an edge case. Carrying the interval across would break both properties
    hour anchoring exists to provide: an hour would no longer rebuild from its own bronze,
    and an as-of query would have to scan the previous partition.
    """
    frame = snapshots(spark, [
        (t(10, 59, 41), "DIAMOND", [level(100.0)], []),
        (t(11, 0, 21), "DIAMOND", [level(100.0)], []),
    ])

    sell_rows = sorted(
        (r for r in encode_depth(frame).collect() if r.side == "SELL"),
        key=lambda r: r.valid_from,
    )

    assert [(r.valid_from, r.valid_to) for r in sell_rows] == [
        (t(10, 59, 41), t(11, 0, 0)),
        (t(11, 0, 21), t(12, 0, 0)),
    ]


def test_rebuilding_one_hour_alone_matches_rebuilding_it_alongside_the_next(spark):
    """The Phase 3 exit criterion: a partition must rebuild identically in isolation.

    If the last interval of an hour is left open, its valid_to depends on whether the next
    hour happened to be in the same batch, and the same partition yields different output
    on reprocessing.
    """
    across_two_hours = [
        (t(10, 59, 21), "DIAMOND", [level(100.0)], []),
        (t(10, 59, 41), "DIAMOND", [level(101.0)], []),
        (t(11, 0, 21), "DIAMOND", [level(101.0)], []),
    ]
    hour_ten_only = [row for row in across_two_hours if row[0].hour == 10]

    def hour_ten_rows(data):
        return sorted(
            (r.valid_from, r.valid_to, r.price_per_unit)
            for r in encode_depth(snapshots(spark, data)).collect()
            if r.side == "SELL" and r.valid_from.hour == 10
        )

    assert hour_ten_rows(hour_ten_only) == hour_ten_rows(across_two_hours)
