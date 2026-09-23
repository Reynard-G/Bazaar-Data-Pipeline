"""Reading raw bronze objects into the frame the silver transforms consume.

Bronze objects are exactly what Hypixel served, gzipped, keyed by lastUpdated. The reader
never infers a schema: `products` is a map of ~2,200 keys, so inference would produce one
column per product and change shape whenever Hypixel lists a new item.
"""

import gzip
import json
from datetime import datetime, timedelta, timezone

from tests.builders import bazaar_payload, entry, write_bronze

from silver.bronze import read_bronze, read_staged, stage_bronze
from silver.depth import encode_depth
from silver.quotes import encode_quotes

MOMENT = datetime(2026, 9, 18, 15, 35, 41)
LAST_UPDATED_MS = int(MOMENT.replace(tzinfo=timezone.utc).timestamp() * 1000)


def test_a_bronze_object_becomes_one_row_per_product(spark, tmp_path):
    write_bronze(tmp_path, bazaar_payload(
        LAST_UPDATED_MS,
        DIAMOND=([entry(100.0)], [entry(90.0)]),
        EMERALD=([entry(5.0)], []),
    ))

    rows = read_bronze(spark, str(tmp_path)).snapshots.collect()

    assert sorted(r.product_id for r in rows) == ["DIAMOND", "EMERALD"]
    diamond = next(r for r in rows if r.product_id == "DIAMOND")
    assert diamond.source_timestamp == MOMENT
    assert [(e.pricePerUnit, e.amount, e.orders) for e in diamond.buy_summary] == [(100.0, 10, 1)]
    assert [(e.pricePerUnit, e.amount, e.orders) for e in diamond.sell_summary] == [(90.0, 10, 1)]


def test_a_malformed_object_is_rejected_not_silently_dropped(spark, tmp_path):
    # With a declared schema Spark yields an all-null row for an unparseable document, whose
    # null products map then explodes to nothing. The bad object would vanish without trace.
    write_bronze(tmp_path, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))
    (tmp_path / "1789743400000.json.gz").write_bytes(gzip.compress(b"{not json at all", mtime=0))

    bronze = read_bronze(spark, str(tmp_path))

    assert [r.product_id for r in bronze.snapshots.collect()] == ["DIAMOND"]
    assert bronze.rejects.count() == 1


def test_bronze_reads_compose_with_delta_encoding(spark, tmp_path):
    for offset, price in ((0, 100.0), (20, 100.0), (40, 101.0)):
        moment = MOMENT + timedelta(seconds=offset)
        write_bronze(tmp_path, bazaar_payload(
            int(moment.replace(tzinfo=timezone.utc).timestamp() * 1000),
            DIAMOND=([entry(price)], [entry(90.0)]),
        ))

    depth = encode_depth(read_bronze(spark, str(tmp_path)).snapshots)
    sell = sorted((r for r in depth.collect() if r.side == "SELL"), key=lambda r: r.valid_from)

    assert [(r.valid_from, r.price_per_unit) for r in sell] == [
        (MOMENT, 100.0),
        (MOMENT + timedelta(seconds=40), 101.0),
    ]


def test_products_are_counted_without_exploding_the_document(spark, tmp_path):
    # The snapshot index needs one row per snapshot carrying how many products it held.
    # Counting keys on the map costs one row per document; exploding first and grouping back
    # down shuffles one row per product to reach the same number.
    write_bronze(tmp_path, bazaar_payload(
        LAST_UPDATED_MS,
        DIAMOND=([entry(100.0)], [entry(90.0)]),
        EMERALD=([entry(5.0)], []),
    ))

    documents = read_bronze(spark, str(tmp_path)).documents.collect()

    assert [(r.source_timestamp, r.product_count) for r in documents] == [(MOMENT, 2)]


def test_a_malformed_object_never_reaches_the_document_grain(spark, tmp_path):
    write_bronze(tmp_path, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))
    (tmp_path / "1789743400000.json.gz").write_bytes(gzip.compress(b"{not json at all", mtime=0))

    documents = read_bronze(spark, str(tmp_path)).documents.collect()

    assert [(r.source_timestamp, r.product_count) for r in documents] == [(MOMENT, 1)]


def test_staging_reproduces_what_reading_bronze_directly_gives(spark, tmp_path):
    """Staging exists for speed, so it must be indistinguishable in content.

    Bronze is gzipped JSON and every consumer that touches it pays the parse again. Parsing
    once into Parquet is only worth doing if the rows are the same rows.
    """
    bronze, staging = tmp_path / "bronze", tmp_path / "staging"
    bronze.mkdir()
    for offset in (0, 20):
        write_bronze(bronze, bazaar_payload(
            LAST_UPDATED_MS + offset * 1000,
            DIAMOND=([entry(100.0)], [entry(90.0)]),
            EMERALD=([entry(5.0)], []),
        ))

    direct = read_bronze(spark, str(bronze))
    stage_bronze(spark, str(bronze), str(staging))
    staged = read_staged(spark, str(staging))

    assert sorted(str(r) for r in staged.snapshots.collect()) == sorted(
        str(r) for r in direct.snapshots.collect()
    )
    assert sorted(str(r) for r in staged.documents.collect()) == sorted(
        str(r) for r in direct.documents.collect()
    )


def test_staging_carries_a_malformed_object_through_as_one_reject(spark, tmp_path):
    # explode_outer keeps an unparseable document as a single row rather than dropping it,
    # which is what lets one pass over bronze produce both halves of the read.
    bronze, staging = tmp_path / "bronze", tmp_path / "staging"
    bronze.mkdir()
    write_bronze(bronze, bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0)], [])))
    (bronze / "1789743400000.json.gz").write_bytes(gzip.compress(b"{not json at all", mtime=0))

    stage_bronze(spark, str(bronze), str(staging))
    staged = read_staged(spark, str(staging))

    assert [r.product_id for r in staged.snapshots.collect()] == ["DIAMOND"]
    assert staged.rejects.count() == 1


def test_quick_status_reaches_quotes_through_the_staged_parse(spark, tmp_path):
    # Moving-week totals are declared bigint: the largest seen is 1.44 billion, already
    # within a factor of two of the int32 ceiling, so this one sits past it.
    bronze, staging = tmp_path / "bronze", tmp_path / "staging"
    bronze.mkdir()
    payload = bazaar_payload(LAST_UPDATED_MS, DIAMOND=([entry(100.0, amount=7)], []))
    payload["products"]["DIAMOND"]["quick_status"]["buyMovingWeek"] = 3_000_000_000
    write_bronze(bronze, payload)

    stage_bronze(spark, str(bronze), str(staging))
    row = encode_quotes(read_staged(spark, str(staging)).snapshots).collect()[0]

    assert row.quick_buy_moving_week == 3_000_000_000
    assert (row.quick_buy_price, row.quick_buy_volume, row.quick_buy_orders) == (100.0, 7, 1)
    assert row.quick_sell_price is None
    assert row.quick_sell_orders == 0
