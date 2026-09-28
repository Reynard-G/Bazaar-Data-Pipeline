"""Staging raw bronze objects into the frames the silver transforms consume.

Bronze objects are exactly what Hypixel served, gzipped, keyed by lastUpdated. The reader
never infers a schema: `products` is a map of ~2,200 keys, so inference would produce one
column per product and change shape whenever Hypixel lists a new item.
"""

import gzip
from datetime import datetime, timedelta, timezone

import pytest

from tests.builders import bazaar_payload, entry, write_bronze

from silver.bronze import BronzeRead, read_staged, stage_bronze
from silver.depth import encode_depth
from silver.quotes import encode_quotes

MOMENT = datetime(2026, 9, 18, 15, 35, 41)
LAST_UPDATED_MS = int(MOMENT.replace(tzinfo=timezone.utc).timestamp() * 1000)


@pytest.fixture
def bronze(tmp_path):
    directory = tmp_path / "bronze"
    directory.mkdir()
    return directory


def stage(spark, bronze) -> BronzeRead:
    """Parse bronze once into Parquet and read it back, as the job does."""
    staging = bronze.parent / "staging"
    stage_bronze(spark, str(bronze), str(staging))
    return read_staged(spark, str(staging))


def write_malformed(bronze) -> None:
    (bronze / "1789743400000.json.gz").write_bytes(gzip.compress(b"{not json at all", mtime=0))


def test_a_bronze_object_becomes_one_row_per_product(spark, bronze):
    write_bronze(bronze, bazaar_payload(
        LAST_UPDATED_MS,
        DIAMOND=([entry(100.0)], [entry(90.0)]),
        EMERALD=([entry(5.0)], []),
    ))

    rows = stage(spark, bronze).snapshots.collect()

    assert sorted(r.product_id for r in rows) == ["DIAMOND", "EMERALD"]
    diamond = next(r for r in rows if r.product_id == "DIAMOND")
    assert diamond.source_timestamp == MOMENT
    assert [(e.pricePerUnit, e.amount, e.orders) for e in diamond.sell_offers] == [(100.0, 10, 1)]
    assert [(e.pricePerUnit, e.amount, e.orders) for e in diamond.buy_orders] == [(90.0, 10, 1)]


def test_a_malformed_object_is_carried_through_as_one_reject(spark, bronze):
    # With a declared schema Spark yields an all-null row for an unparseable document.
    # explode_outer keeps it as a single row rather than dropping it, which is what lets one
    # pass over bronze produce both the good rows and the rejects.
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))
    write_malformed(bronze)

    staged = stage(spark, bronze)

    assert [r.product_id for r in staged.snapshots.collect()] == ["DIAMOND"]
    assert staged.rejects.count() == 1


def test_staged_rows_compose_with_delta_encoding(spark, bronze):
    for offset, price in ((0, 100.0), (20, 100.0), (40, 101.0)):
        moment = MOMENT + timedelta(seconds=offset)
        write_bronze(bronze, bazaar_payload(
            int(moment.replace(tzinfo=timezone.utc).timestamp() * 1000),
            DIAMOND=([entry(price)], [entry(90.0)]),
        ))

    depth = encode_depth(stage(spark, bronze).snapshots)
    sell = sorted((r for r in depth.collect() if r.side == "SELL"), key=lambda r: r.valid_from)

    assert [(r.valid_from, r.price_per_unit) for r in sell] == [
        (MOMENT, 100.0),
        (MOMENT + timedelta(seconds=40), 101.0),
    ]


def test_each_snapshot_counts_its_products(spark, bronze):
    # The snapshot index needs one row per snapshot carrying how many products it held.
    write_bronze(bronze, bazaar_payload(
        LAST_UPDATED_MS,
        DIAMOND=([entry(100.0)], [entry(90.0)]),
        EMERALD=([entry(5.0)], []),
    ))

    documents = stage(spark, bronze).documents.collect()

    assert [(r.source_timestamp, r.product_count) for r in documents] == [(MOMENT, 2)]


def test_a_malformed_object_never_reaches_the_document_grain(spark, bronze):
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))
    write_malformed(bronze)

    documents = stage(spark, bronze).documents.collect()

    assert [(r.source_timestamp, r.product_count) for r in documents] == [(MOMENT, 1)]


def test_quick_status_reaches_quotes_through_the_staged_parse(spark, bronze):
    # Weekly totals are 64-bit: the largest seen is 1.44 billion, within a factor of two of
    # the 32-bit ceiling, so this one sits past it.
    payload = bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0, amount=7)], []))
    payload["products"]["DIAMOND"]["quick_status"] |= {
        "buyVolume": 7, "buyOrders": 1, "buyMovingWeek": 3_000_000_000,
        "sellVolume": 0, "sellOrders": 0, "sellMovingWeek": 0,
    }
    write_bronze(bronze, payload)

    row = encode_quotes(stage(spark, bronze).snapshots).collect()[0]

    assert row.quick_buy_moving_week == 3_000_000_000
    assert (row.quick_buy_volume, row.quick_buy_orders) == (7, 1)
    assert (row.quick_sell_volume, row.quick_sell_orders, row.quick_sell_moving_week) == (0, 0, 0)


def test_a_quick_status_missing_its_volume_fields_gives_nulls(spark, bronze):
    # bazaar_payload's quick_status carries only the two prices, as a sparse payload might.
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))

    row = encode_quotes(stage(spark, bronze).snapshots).collect()[0]

    assert row.quick_buy_volume is None
    assert row.quick_sell_moving_week is None
