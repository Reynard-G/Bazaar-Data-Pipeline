"""The product dimension, which has to keep what the catalogue lacks.

Roughly 53% of live Bazaar products have no entry in the items catalog: tiered enchantment
books, shards, faction tokens and essences. They must survive the join, not be dropped.
"""

import gzip
import json

from pyspark.sql import functions as F

from tests.builders import write_items

from silver.products import build_product_dimension, read_items

from datetime import date, datetime, timezone

CATALOG_MS = 1789686143064
CATALOG_DAY = date(2026, 9, 17)  # the day CATALOG_MS falls on, and the usual bound here
BATCH_DATE = date(2026, 9, 19)


def test_the_items_catalog_becomes_one_row_per_item(spark, tmp_path):
    # category is absent on 54% of the real catalog and npc_sell_price on 57%, so the
    # dimension has to carry nulls rather than assume every item is fully described.
    write_items(tmp_path, [
        {"id": "DIAMOND", "name": "Diamond", "tier": "COMMON", "category": "MINING", "npc_sell_price": 8.0},
        {"id": "ROUGH_RUBY_GEM", "name": "Rough Ruby Gem", "material": "SKULL_ITEM"},
    ], CATALOG_MS)

    rows = {r.product_id: r for r in read_items(spark, str(tmp_path), CATALOG_DAY).collect()}

    assert rows["DIAMOND"].item_name == "Diamond"
    assert rows["DIAMOND"].category == "MINING"
    assert rows["DIAMOND"].npc_sell_price == 8.0
    assert rows["ROUGH_RUBY_GEM"].item_name == "Rough Ruby Gem"
    assert rows["ROUGH_RUBY_GEM"].category is None
    assert rows["ROUGH_RUBY_GEM"].npc_sell_price is None


def traded(spark, *product_ids):
    return spark.createDataFrame([(p,) for p in product_ids], "product_id string")


def test_a_traded_product_missing_from_the_catalog_survives_as_bazaar_native(spark, tmp_path):
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}], CATALOG_MS)
    catalog = read_items(spark, str(tmp_path), CATALOG_DAY)

    dimension = build_product_dimension(
        traded(spark, "DIAMOND", "ENCHANTMENT_ULTIMATE_ONE_FOR_ALL_1"), catalog, batch_date=BATCH_DATE
    )

    rows = {r.product_id: r for r in dimension.collect()}
    assert rows["DIAMOND"].is_bazaar_native is False
    assert rows["DIAMOND"].item_name == "Diamond"
    assert rows["DIAMOND"].tier == "COMMON"

    native = rows["ENCHANTMENT_ULTIMATE_ONE_FOR_ALL_1"]
    assert native.is_bazaar_native is True
    assert native.item_name is None


def test_a_bazaar_native_product_is_valid_from_the_start_of_the_day_built(
    spark, tmp_path, host_off_utc
):
    """With no catalogue version to open it, the row opens where the day being built does.

    The day becomes an instant here, so it has to be midnight UTC on any host: a naive
    midnight converts through the process zone and would open the row hours late. The
    epoch value is compared so nothing converts back.
    """
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond"}], CATALOG_MS)
    catalog = read_items(spark, str(tmp_path), CATALOG_DAY)

    dimension = build_product_dimension(traded(spark, "SHARD_KUUDRA"), catalog, batch_date=BATCH_DATE)

    row = dimension.select(F.unix_micros("valid_from").alias("micros")).first()
    assert row.micros == int(datetime(2026, 9, 19, tzinfo=timezone.utc).timestamp()) * 1_000_000


def version_at(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)


def test_the_dimension_versions_attributes_only_when_they_change(spark, tmp_path):
    """SCD Type 2: a new row per attribute change, not per catalogue snapshot.

    The catalogue is fetched daily but changes rarely, so versioning on every snapshot
    would grow the dimension without recording anything.
    """
    first, second, third = CATALOG_MS, CATALOG_MS + 86_400_000, CATALOG_MS + 172_800_000
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}], first)
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}], second)
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "UNCOMMON"}], third)

    # Bounded past the third version, so all three are in scope for the day being built.
    catalog = read_items(spark, str(tmp_path), version_at(third).date())
    dimension = build_product_dimension(traded(spark, "DIAMOND"), catalog, BATCH_DATE)
    rows = sorted(dimension.collect(), key=lambda r: r.valid_from)

    assert [(r.tier, r.valid_from, r.valid_to, r.is_current) for r in rows] == [
        ("COMMON", version_at(first), version_at(third), False),
        ("UNCOMMON", version_at(third), None, True),
    ]


def test_the_catalogue_stops_at_the_end_of_the_day_being_built(spark, tmp_path):
    """A day is only replayable if the catalogue it reads is the one that day saw.

    The items endpoint is fetched daily and the lake keeps every version, so an unbounded
    read gives a rebuild attributes and version rows that did not exist on the day it
    claims to describe.
    """
    day_before = CATALOG_MS - 86_400_000
    day_after = CATALOG_MS + 86_400_000
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}], day_before)
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "UNCOMMON"}], day_after)

    catalog = read_items(spark, str(tmp_path), through=version_at(CATALOG_MS).date())

    assert [r.tier for r in catalog.collect()] == ["COMMON"]


def test_the_catalogue_includes_the_version_fetched_on_the_day_itself(spark, tmp_path):
    # The items snapshot is collected at 00:15 UTC, so the version describing a day arrives
    # just after that day's own midnight. Bounding at the start of the day would miss it.
    quarter_past_midnight = int(datetime(2026, 9, 18, 0, 15, tzinfo=timezone.utc).timestamp() * 1000)
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "RARE"}], quarter_past_midnight)

    catalog = read_items(spark, str(tmp_path), through=date(2026, 9, 18))

    assert [r.tier for r in catalog.collect()] == ["RARE"]


def test_the_catalogue_bound_holds_on_a_host_off_utc(spark, tmp_path, host_off_utc):
    """The next day's catalogue is fetched at 00:15 UTC, just past the bound.

    Built from a naive datetime, the bound was midnight in the host's zone: on a UTC-5 host
    that is 05:00 UTC, so building a day read the catalogue fetched the morning after it,
    the lookahead the bound exists to prevent.
    """
    next_quarter_past = int(datetime(2026, 9, 19, 0, 15, tzinfo=timezone.utc).timestamp() * 1000)
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}], CATALOG_MS)
    write_items(tmp_path, [{"id": "DIAMOND", "name": "Diamond", "tier": "RARE"}], next_quarter_past)

    catalog = read_items(spark, str(tmp_path), through=date(2026, 9, 18))

    assert [r.tier for r in catalog.collect()] == ["COMMON"]
