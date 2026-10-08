"""Quality checks. Nothing is dropped: anomalies become exception rows.

A failing check must never stop the batch. These conditions come from a third-party source
that can and does emit odd books, and halting would turn a data quirk into an outage.
"""

import json
from datetime import date

from tests.builders import at, collect, level, snapshots

from silver.checks import check_level_order, check_quotes
from silver.quotes import encode_quotes

BATCH_DATE = date(2026, 9, 18)


def test_a_book_whose_levels_run_the_wrong_way_is_reported(con):
    # Sell offers ascend away from the spread, buy orders descend. A side that does not is
    # either a source defect or a parsing error, and either way the derived top of book
    # cannot be trusted.
    books = snapshots(con, [
        (at(0), "ORDERLY", [level(100.0), level(101.0)], [level(90.0), level(89.0)]),
        (at(0), "REVERSED", [level(101.0), level(100.0)], []),
    ])

    rows = collect(check_level_order(encode_quotes(books), batch_date=BATCH_DATE))

    assert [r.product_id for r in rows] == ["REVERSED"]
    assert rows[0].exception_type == "LEVEL_ORDER"
    assert rows[0].batch_date == BATCH_DATE
    assert json.loads(rows[0].details_json) == {
        "side": "SELL",
        "depth_level": 1,
        "snapshots_unordered": 1,
        "first_seen": "2026-09-18T10:00:00.000Z",
        "last_seen": "2026-09-18T10:00:00.000Z",
    }


def test_a_crossed_book_becomes_an_exception_stamped_in_utc(con):
    # The margin a crossed book implies was never executable, so it is recorded and the
    # gold layer excludes it deliberately rather than discovering it as an outlier. Its
    # moment is written as UTC, never in the session's zone, five hours earlier.
    books = snapshots(con, [
        (at(0), "CROSSED", [level(90.0)], [level(100.0)]),
        (at(0), "NORMAL", [level(110.0)], [level(100.0)]),
    ])

    rows = collect(check_quotes(encode_quotes(books), batch_date=BATCH_DATE))

    assert [r.product_id for r in rows] == ["CROSSED"]
    assert rows[0].exception_type == "CROSSED_BOOK"
    assert json.loads(rows[0].details_json) == {
        "source_timestamp": "2026-09-18T10:00:00.000Z",
        "best_sell_price": 90.0,
        "best_buy_price": 100.0,
    }


def test_only_a_product_with_no_orders_on_either_side_is_zero_volume(con):
    # A single empty side is ordinary: 17% of sides are empty at any moment. Flagging those
    # would bury the genuinely untraded products in noise.
    books = snapshots(con, [
        (at(0), "DEAD", [], []),
        (at(0), "ONE_SIDED", [level(100.0)], []),
    ])

    rows = collect(check_quotes(encode_quotes(books), batch_date=BATCH_DATE))

    assert [(r.product_id, r.exception_type) for r in rows] == [("DEAD", "ZERO_VOLUME")]


def test_a_persistently_untraded_product_is_reported_once_not_once_per_snapshot(con):
    """Zero volume is a state, not an event.

    Measured on a real half hour, 337 of 2,197 products are untraded throughout. Reporting
    each snapshot put 31,367 rows into the exceptions table for 31 minutes, roughly 1.5M a
    day, against a useful signal of about 1,200 unmatched products.
    """
    books = snapshots(con, [
        (at(0), "DEAD", [], []),
        (at(20), "DEAD", [], []),
        (at(40), "DEAD", [], []),
    ])

    rows = collect(check_quotes(encode_quotes(books), batch_date=BATCH_DATE))

    assert len(rows) == 1
    assert rows[0].product_id == "DEAD"
    assert rows[0].exception_type == "ZERO_VOLUME"
    assert json.loads(rows[0].details_json) == {
        "snapshots_untraded": 3,
        "first_seen": "2026-09-18T10:00:00.000Z",
        "last_seen": "2026-09-18T10:00:40.000Z",
    }


def test_a_persistently_unordered_book_is_reported_once_not_once_per_snapshot(con):
    """An out-of-order book is a state, like zero volume, and is summarised per product.

    The same defect persists across every snapshot until the source corrects it, so
    reporting per snapshot would bury the signal exactly as it did for ZERO_VOLUME.
    """
    books = snapshots(con, [
        (at(0), "REVERSED", [level(101.0), level(100.0)], []),
        (at(20), "REVERSED", [level(101.0), level(100.0)], []),
        (at(40), "REVERSED", [level(101.0), level(100.0)], []),
    ])

    rows = collect(check_level_order(encode_quotes(books), batch_date=BATCH_DATE))

    assert len(rows) == 1
    assert json.loads(rows[0].details_json)["snapshots_unordered"] == 3
