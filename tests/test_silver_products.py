"""The product dimension and the exceptions it routes around.

Roughly 53% of live Bazaar products have no entry in the items catalog: tiered enchantment
books, shards, faction tokens and essences. They must survive the join, not be dropped.
"""

import gzip
import json

from silver.products import build_product_dimension, read_items

from datetime import datetime

CATALOG_MS = 1789686143064
BATCH_AT = datetime(2026, 9, 19, 3, 0, 0)


def write_items(directory, items: list[dict]) -> None:
    doc = {"success": True, "lastUpdated": CATALOG_MS, "items": items}
    (directory / f"{CATALOG_MS}.json.gz").write_bytes(gzip.compress(json.dumps(doc).encode(), mtime=0))


def test_the_items_catalog_becomes_one_row_per_item(spark, tmp_path):
    # category is absent on 54% of the real catalog and npc_sell_price on 57%, so the
    # dimension has to carry nulls rather than assume every item is fully described.
    write_items(tmp_path, [
        {"id": "DIAMOND", "name": "Diamond", "tier": "COMMON", "category": "MINING", "npc_sell_price": 8.0},
        {"id": "ROUGH_RUBY_GEM", "name": "Rough Ruby Gem", "material": "SKULL_ITEM"},
    ])

    rows = {r.product_id: r for r in read_items(spark, str(tmp_path)).collect()}

    assert rows["DIAMOND"].item_name == "Diamond"
    assert rows["DIAMOND"].category == "MINING"
    assert rows["DIAMOND"].npc_sell_price == 8.0
    assert rows["ROUGH_RUBY_GEM"].item_name == "Rough Ruby Gem"
    assert rows["ROUGH_RUBY_GEM"].category is None
    assert rows["ROUGH_RUBY_GEM"].npc_sell_price is None


def traded(spark, *product_ids):
    return spark.createDataFrame([(p,) for p in product_ids], "product_id string")


def test_a_traded_product_missing_from_the_catalog_survives_as_bazaar_native(spark, tmp_path):
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}])
    catalog = read_items(spark, str(tmp_path))

    built = build_product_dimension(
        traded(spark, "DIAMOND", "ENCHANTMENT_ULTIMATE_ONE_FOR_ALL_1"), catalog, detected_at=BATCH_AT
    )

    rows = {r.product_id: r for r in built.dimension.collect()}
    assert rows["DIAMOND"].is_bazaar_native is False
    assert rows["DIAMOND"].item_name == "Diamond"
    assert rows["DIAMOND"].tier == "COMMON"

    native = rows["ENCHANTMENT_ULTIMATE_ONE_FOR_ALL_1"]
    assert native.is_bazaar_native is True
    assert native.item_name is None


def test_unmatched_products_are_recorded_as_exceptions_with_a_reason(spark, tmp_path):
    # detected_at is supplied by the caller rather than read from the clock, so reprocessing
    # a past batch reproduces the same rows instead of stamping them with today's date.
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond"}])
    catalog = read_items(spark, str(tmp_path))

    built = build_product_dimension(
        traded(spark, "DIAMOND", "SHARD_KUUDRA"), catalog, detected_at=BATCH_AT
    )

    rows = built.exceptions.collect()
    assert len(rows) == 1
    assert rows[0].product_id == "SHARD_KUUDRA"
    assert rows[0].exception_type == "UNMATCHED_IN_ITEMS"
    assert rows[0].detected_at == BATCH_AT
