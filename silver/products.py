"""The product dimension: every product traded on a day, with the catalogue's attributes
where the items catalog has an entry for it."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from silver.timestamps import timestamp_literal

# Only id, name and material appear on every item. tier covers 85%, category 46% and
# npc_sell_price 43%, so everything except the identifier and name is nullable by nature.
ITEMS_SCHEMA = (
    "success boolean, lastUpdated bigint, "
    "items array<struct<id:string, name:string, tier:string, category:string, "
    "npc_sell_price:double>>"
)


def read_items(spark: SparkSession, path: str, through: date) -> DataFrame:
    """One row per catalogue entry, up to the end of `through`.

    The items endpoint returns an array, not a map. It is fetched daily and the lake keeps
    every version, so reading all of them would attach versions to a day that did not exist
    on it: a rebuild months later would open SCD Type 2 rows the original run never saw and
    the day would no longer replay identically. The bound is exclusive at the following
    midnight rather than at the day's own start, because the version describing a day is
    collected at 00:15 UTC on that day.
    """
    following_midnight = datetime.combine(through + timedelta(days=1), time(), timezone.utc)
    documents = (
        spark.read.schema(ITEMS_SCHEMA)
        .option("multiLine", "true")
        .json(path)
        .filter(F.timestamp_millis("lastUpdated") < timestamp_literal(following_midnight))
    )
    return documents.select(
        F.timestamp_millis("lastUpdated").alias("source_timestamp"),
        F.explode("items").alias("item"),
    ).select(
        "source_timestamp",
        F.col("item.id").alias("product_id"),
        F.col("item.name").alias("item_name"),
        F.col("item.category").alias("category"),
        F.col("item.tier").alias("tier"),
        F.col("item.npc_sell_price").alias("npc_sell_price"),
    )


def build_product_dimension(
    traded_products: DataFrame, catalog: DataFrame, batch_date: date
) -> DataFrame:
    """Attach catalogue attributes to every traded product.

    The join is a left join by necessity, not by preference. Roughly 53% of live Bazaar
    products have no catalogue entry, so an inner join would silently discard more than half
    the market, and a failing join would stop the pipeline on a permanent condition. Those
    products are carried as bazaar-native, which is the record that they are uncatalogued:
    the condition never changes, so it is a property of the product and not a daily
    exception.

    batch_date is the day being built rather than the wall clock, so reprocessing a past
    day reproduces the same valid_from for bazaar-native products, the start of that day,
    instead of restamping them with today.
    """
    history = Window.partitionBy("product_id").orderBy("source_timestamp")
    attributes = F.struct("item_name", "category", "tier", "npc_sell_price")

    # Type 2 versioning: the catalogue is fetched daily but changes rarely, so a row is
    # opened when an attribute changes rather than once per snapshot. Same shape as the
    # depth delta encoding, over catalogue versions instead of order books.
    versioned = (
        catalog.withColumn("previous_attributes", F.lag(attributes).over(history))
        .filter(F.col("previous_attributes").isNull() | (attributes != F.col("previous_attributes")))
        .withColumn("valid_to", F.lead("source_timestamp").over(history))
        .select(
            "product_id",
            "item_name",
            "category",
            "tier",
            "npc_sell_price",
            F.col("source_timestamp").alias("valid_from"),
            "valid_to",
            F.lit(True).alias("in_catalog"),
        )
    )

    day_start = datetime.combine(batch_date, time(), timezone.utc)
    joined = traded_products.join(versioned, on="product_id", how="left")
    return (
        joined.withColumn("is_bazaar_native", F.col("in_catalog").isNull())
        # A product with no catalogue entry has no observed version, so the start of the day
        # being built is the earliest moment we can honestly say we saw it traded and unlisted.
        .withColumn("valid_from", F.coalesce("valid_from", timestamp_literal(day_start)))
        .withColumn("is_current", F.col("valid_to").isNull())
        .drop("in_catalog")
    )
