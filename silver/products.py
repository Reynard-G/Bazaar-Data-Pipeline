"""The product dimension: every product traded on a day, with the catalogue's attributes
where the items catalog has an entry for it."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from duckdb import DuckDBPyConnection, DuckDBPyRelation

from silver.bronze import list_objects, read_json
from silver.timestamps import EPOCH, from_epoch_ms, timestamp_literal

# Only id, name and material appear on every item. tier covers 85%, category 46% and
# npc_sell_price 43%, so everything except the identifier and name is nullable by nature.
ITEMS_COLUMNS = {
    "lastUpdated": "BIGINT",
    "items": "STRUCT(id VARCHAR, name VARCHAR, tier VARCHAR, category VARCHAR, npc_sell_price DOUBLE)[]",
}


def read_items(con: DuckDBPyConnection, path: str, through: date) -> DuckDBPyRelation:
    """One row per catalogue entry, up to the end of `through`.

    The items endpoint returns an array, not a map. It is fetched daily and the lake keeps
    every version, so reading all of them would attach versions to a day that did not exist
    on it: a rebuild months later would open SCD Type 2 rows the original run never saw and
    the day would no longer replay identically. The bound is exclusive at the following
    midnight rather than at the day's own start, because the version describing a day is
    collected at 00:15 UTC on that day.
    """
    following_midnight = datetime.combine(through + timedelta(days=1), time(), timezone.utc)
    bound_ms = (following_midnight - EPOCH) // timedelta(milliseconds=1)
    return read_json(con, list_objects(con, path), ITEMS_COLUMNS).query("documents", f"""
        SELECT
          source_timestamp,
          item.id AS product_id,
          item.name AS item_name,
          item.category AS category,
          item.tier AS tier,
          item.npc_sell_price AS npc_sell_price
        FROM (
          SELECT {from_epoch_ms("lastUpdated")} AS source_timestamp, unnest(items) AS item
          FROM documents
          WHERE lastUpdated < {bound_ms}
        )
    """)


def build_product_dimension(
    traded_products: DuckDBPyRelation, catalog: DuckDBPyRelation, batch_date: date
) -> DuckDBPyRelation:
    """Attach catalogue attributes to every traded product.

    The join is a left join by necessity, not by preference. Roughly 53% of live Bazaar
    products have no catalogue entry, so an inner join would silently discard more than half
    the market, and a failing join would stop the pipeline on a permanent condition. Those
    products are carried as bazaar-native, which is the record that they are uncatalogued:
    the condition never changes, so it is a property of the product and not a daily
    exception.

    Type 2 versioning: the catalogue is fetched daily but changes rarely, so a row is opened
    when an attribute changes rather than once per catalogue version. IS DISTINCT FROM
    counts an attribute appearing or disappearing as a change.

    batch_date is the day being built rather than the wall clock, so reprocessing a past
    day reproduces the same valid_from for bazaar-native products, the start of that day,
    instead of restamping them with today.
    """
    versioned = catalog.query("catalog", """
        WITH changes AS (
          SELECT
            *,
            struct_pack(item_name, category, tier, npc_sell_price) AS attributes,
            lag(struct_pack(item_name, category, tier, npc_sell_price)) OVER history AS previous_attributes
          FROM catalog
          WINDOW history AS (PARTITION BY product_id ORDER BY source_timestamp)
        )
        SELECT
          product_id,
          item_name,
          category,
          tier,
          npc_sell_price,
          source_timestamp AS valid_from,
          lead(source_timestamp) OVER (PARTITION BY product_id ORDER BY source_timestamp) AS valid_to
        FROM changes
        WHERE previous_attributes IS NULL OR attributes IS DISTINCT FROM previous_attributes
    """)
    day_start = datetime.combine(batch_date, time(), timezone.utc)
    return traded_products.set_alias("traded").join(
        versioned.set_alias("versioned"), "traded.product_id = versioned.product_id", how="left"
    ).project(f"""
        traded.product_id AS product_id,
        versioned.item_name AS item_name,
        versioned.category AS category,
        versioned.tier AS tier,
        versioned.npc_sell_price AS npc_sell_price,
        coalesce(versioned.valid_from, {timestamp_literal(day_start)}) AS valid_from,
        versioned.valid_to AS valid_to,
        versioned.product_id IS NULL AS is_bazaar_native,
        versioned.valid_to IS NULL AS is_current
    """)
