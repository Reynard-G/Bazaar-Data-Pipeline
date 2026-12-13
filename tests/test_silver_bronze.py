"""Staging raw bronze objects into the quote grain the silver tables are built from.

Bronze objects are exactly what Hypixel served, gzipped, keyed by lastUpdated. The reader
never infers a schema: `products` is a map of ~2,200 keys, so inference would produce one
column per product and change shape whenever Hypixel lists a new item.
"""

import gzip
import json
from datetime import datetime, timezone

import pytest

from tests.builders import bazaar_payload, collect, count, entry, write_bronze

from silver.bronze import stage_bronze

MOMENT = datetime(2026, 9, 18, 15, 35, 41, tzinfo=timezone.utc)
LAST_UPDATED_MS = int(MOMENT.timestamp() * 1000)
MALFORMED = b"{not json at all"


@pytest.fixture
def bronze(tmp_path):
    directory = tmp_path / "bronze"
    directory.mkdir()
    return directory


def write_malformed(bronze) -> None:
    (bronze / "1789743400000.json.gz").write_bytes(gzip.compress(MALFORMED, mtime=0))


def test_a_bronze_object_becomes_one_quote_row_per_product(con, bronze):
    write_bronze(bronze, bazaar_payload(
        LAST_UPDATED_MS,
        DIAMOND=([entry(100.0)], [entry(90.0)]),
        EMERALD=([entry(5.0)], []),
    ))

    rows = collect(stage_bronze(con, str(bronze)).quotes)

    assert sorted(r.product_id for r in rows) == ["DIAMOND", "EMERALD"]
    diamond = next(r for r in rows if r.product_id == "DIAMOND")
    assert diamond.source_timestamp == MOMENT
    assert (diamond.best_sell_price, diamond.best_buy_price) == (100.0, 90.0)


def test_objects_in_hour_directories_are_all_read(con, bronze):
    # The collector keys bronze by dt= and hr=, so a day is read from every hour beneath it.
    for hour, offset_ms in (("hr=15", 0), ("hr=16", 3_600_000)):
        (bronze / hour).mkdir()
        write_bronze(bronze / hour, bazaar_payload(LAST_UPDATED_MS + offset_ms, DIAMOND=([entry(100.0)], [])))

    assert count(stage_bronze(con, str(bronze)).documents) == 2


def test_a_malformed_object_is_carried_through_as_one_reject_with_its_text(con, bronze):
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))
    write_malformed(bronze)

    staged = stage_bronze(con, str(bronze))

    assert [r.product_id for r in collect(staged.quotes)] == ["DIAMOND"]
    rejects = collect(staged.rejects)
    assert len(rejects) == 1
    assert rejects[0].object_key.endswith("1789743400000.json.gz")
    assert rejects[0].raw == MALFORMED.decode()


def test_an_object_with_no_products_is_a_reject(con, bronze):
    # It parses, but nothing in it can become a quote. Dropped quietly, a day of these would
    # look like an outage of the collector rather than of the source.
    write_bronze(bronze, {"success": True, "lastUpdated": LAST_UPDATED_MS, "products": {}})

    staged = stage_bronze(con, str(bronze))

    assert count(staged.quotes) == 0
    assert [r.raw for r in collect(staged.rejects)] == [None]


def test_an_object_with_no_snapshot_time_is_a_reject_and_none_of_its_products_are_quoted(con, bronze):
    payload = bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], []))
    del payload["lastUpdated"]
    (bronze / "1789743500000.json.gz").write_bytes(gzip.compress(json.dumps(payload).encode(), mtime=0))

    staged = stage_bronze(con, str(bronze))

    assert count(staged.quotes) == 0
    assert count(staged.rejects) == 1


def test_each_snapshot_counts_its_products(con, bronze):
    # The snapshot index needs one row per snapshot carrying how many products it held.
    write_bronze(bronze, bazaar_payload(
        LAST_UPDATED_MS,
        DIAMOND=([entry(100.0)], [entry(90.0)]),
        EMERALD=([entry(5.0)], []),
    ))

    documents = collect(stage_bronze(con, str(bronze)).documents)

    assert [(r.source_timestamp, r.product_count) for r in documents] == [(MOMENT, 2)]


def test_a_malformed_object_never_reaches_the_document_grain(con, bronze):
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))
    write_malformed(bronze)

    documents = collect(stage_bronze(con, str(bronze)).documents)

    assert [(r.source_timestamp, r.product_count) for r in documents] == [(MOMENT, 1)]


def test_quick_status_reaches_quotes_through_staging(con, bronze):
    # Weekly totals are 64-bit: the largest seen is 1.44 billion, within a factor of two of
    # the 32-bit ceiling, so this one sits past it.
    payload = bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0, amount=7)], []))
    payload["products"]["DIAMOND"]["quick_status"] |= {
        "buyVolume": 7, "buyOrders": 1, "buyMovingWeek": 3_000_000_000,
        "sellVolume": 0, "sellOrders": 0, "sellMovingWeek": 0,
    }
    write_bronze(bronze, payload)

    row = collect(stage_bronze(con, str(bronze)).quotes)[0]

    assert row.quick_buy_moving_week == 3_000_000_000
    assert (row.quick_buy_volume, row.quick_buy_orders) == (7, 1)
    assert (row.quick_sell_volume, row.quick_sell_orders, row.quick_sell_moving_week) == (0, 0, 0)


def test_a_quick_status_missing_its_volume_fields_gives_nulls(con, bronze):
    # bazaar_payload's quick_status carries only the two prices, as a sparse payload might.
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))

    row = collect(stage_bronze(con, str(bronze)).quotes)[0]

    assert row.quick_buy_volume is None
    assert row.quick_sell_moving_week is None


def test_a_day_with_no_bronze_fails_rather_than_building_nothing(con, bronze):
    # A wrong path or an unmounted lake reads as an empty day. Built, it would succeed with
    # every count at zero and no alert would fire; failing trips the build-failed alert.
    with pytest.raises(FileNotFoundError, match="no bronze"):
        stage_bronze(con, str(bronze))


def test_staged_quotes_carry_no_object_key(con, bronze):
    # The key is what finds rejects; written into quotes it would repeat a 90-byte path on
    # every one of 9.4 million rows a day.
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))

    assert "object_key" not in stage_bronze(con, str(bronze)).quotes.columns


def test_empty_status_array_preserves_the_book_with_unknown_totals(con, bronze):
    payload = bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], []))
    payload["products"]["DIAMOND"]["quick_status"] = []
    write_bronze(bronze, payload)

    (row,) = collect(stage_bronze(con, str(bronze)).quotes)
    assert row.best_sell_price == 100.0
    assert row.quick_buy_moving_week is None
    assert row.quick_sell_moving_week is None
