"""The product dimension built from the items catalog, and the exceptions it routes around."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from silver.timestamps import timestamp_literal

# Only id, name and material appear on every item. tier covers 85%, category 46% and
# npc_sell_price 43%, so everything except the identifier and name is nullable by nature.
UNMATCHED_IN_ITEMS = "UNMATCHED_IN_ITEMS"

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


class ProductDimension(NamedTuple):
    """Both halves of the catalogue join. Nothing is dropped: what fails to match is
    carried in the dimension as bazaar-native and recorded in exceptions."""

    dimension: DataFrame
    exceptions: DataFrame


def build_product_dimension(
    traded_products: DataFrame, catalog: DataFrame, detected_at: datetime
) -> ProductDimension:
    """Attach catalogue attributes to every traded product.

    The join is a left join by necessity, not by preference. Roughly 53% of live Bazaar
    products have no catalogue entry, so an inner join would silently discard more than half
    the market, and a failing join would stop the pipeline on a permanent condition.

    detected_at is the batch's logical timestamp rather than the wall clock, so reprocessing
    a past batch reproduces the same exception rows instead of restamping them with today.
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

    joined = traded_products.join(versioned, on="product_id", how="left")
    dimension = (
        joined.withColumn("is_bazaar_native", F.col("in_catalog").isNull())
        # A product with no catalogue entry has no observed version, so this batch's logical
        # timestamp is the earliest moment we can honestly say we saw it traded and unlisted.
        .withColumn("valid_from", F.coalesce("valid_from", timestamp_literal(detected_at)))
        .withColumn("is_current", F.col("valid_to").isNull())
        .drop("in_catalog")
    )

    exceptions = dimension.filter("is_bazaar_native").select(
        "product_id",
        timestamp_literal(detected_at).alias("detected_at"),
        F.lit(UNMATCHED_IN_ITEMS).alias("exception_type"),
        F.to_json(F.struct("product_id")).alias("details_json"),
    )
    return ProductDimension(dimension, exceptions)
