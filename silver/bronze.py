"""Reading raw bronze objects into the frame the silver transforms consume."""

from __future__ import annotations

from typing import NamedTuple

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

_LEVELS = "array<struct<amount:bigint,pricePerUnit:double,orders:int>>"
CORRUPT_COLUMN = "_corrupt_record"

# Declared, never inferred. `products` is a map of ~2,200 keys, so inference would yield one
# column per product and reshape the frame whenever Hypixel lists a new item.
BRONZE_SCHEMA = (
    "success boolean, lastUpdated bigint, "
    f"products map<string, struct<buy_summary:{_LEVELS}, sell_summary:{_LEVELS}>>, "
    f"{CORRUPT_COLUMN} string"
)


class BronzeRead(NamedTuple):
    """The three grains of a read. Nothing is dropped: what fails to parse lands in rejects."""

    snapshots: DataFrame
    documents: DataFrame
    rejects: DataFrame


def read_bronze(spark: SparkSession, path: str) -> BronzeRead:
    """One snapshots row per (snapshot, product), one documents row per snapshot, one
    rejects row per unparseable object."""
    documents = (
        spark.read.schema(BRONZE_SCHEMA)
        .option("multiLine", "true")
        .option("columnNameOfCorruptRecord", CORRUPT_COLUMN)
        .json(path)
    )

    # A document that fails to parse yields nulls throughout, so usability is decided on
    # real columns rather than on Spark's flag. Filtering on the corrupt column directly is
    # refused against a raw JSON source, and the previous workaround cached the whole
    # document frame, which held every parsed products map on the heap and ran a real day
    # out of memory on a 16 GiB task.
    parsed = F.col("lastUpdated").isNotNull() & F.col("products").isNotNull()

    snapshots = (
        documents.filter(parsed)
        .select(
            F.timestamp_millis("lastUpdated").alias("source_timestamp"),
            F.explode("products").alias("product_id", "product"),
        )
        .select("source_timestamp", "product_id", "product.buy_summary", "product.sell_summary")
    )
    # Counting map keys keeps the snapshot index at document grain. Deriving it from the
    # exploded frame instead would shuffle one row per product to produce one row per
    # snapshot.
    document_rows = documents.filter(parsed).select(
        F.timestamp_millis("lastUpdated").alias("source_timestamp"),
        F.size("products").alias("product_count"),
    )
    rejects = documents.filter(~parsed).select(
        F.input_file_name().alias("object_key"), F.col(CORRUPT_COLUMN).alias("raw")
    )
    return BronzeRead(snapshots, document_rows, rejects)
