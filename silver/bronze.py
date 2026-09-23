"""Reading raw bronze objects into the frame the silver transforms consume."""

from __future__ import annotations

from typing import NamedTuple

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F

_LEVELS = "array<struct<amount:bigint,pricePerUnit:double,orders:int>>"
# productId is left out: it repeats the map key it sits under.
QUICK_STATUS = (
    "struct<buyPrice:double,buyVolume:bigint,buyMovingWeek:bigint,buyOrders:int,"
    "sellPrice:double,sellVolume:bigint,sellMovingWeek:bigint,sellOrders:int>"
)
CORRUPT_COLUMN = "_corrupt_record"

# Declared, never inferred. `products` is a map of ~2,200 keys, so inference would yield one
# column per product and reshape the frame whenever Hypixel lists a new item.
BRONZE_SCHEMA = (
    "success boolean, lastUpdated bigint, "
    f"products map<string, struct<buy_summary:{_LEVELS}, sell_summary:{_LEVELS}, "
    f"quick_status:{QUICK_STATUS}>>, "
    f"{CORRUPT_COLUMN} string"
)


class BronzeRead(NamedTuple):
    """The three grains of a read. Nothing is dropped: what fails to parse lands in rejects."""

    snapshots: DataFrame
    documents: DataFrame
    rejects: DataFrame


def _read_documents(spark: SparkSession, path: str) -> DataFrame:
    return (
        spark.read.schema(BRONZE_SCHEMA)
        .option("multiLine", "true")
        .option("columnNameOfCorruptRecord", CORRUPT_COLUMN)
        .json(path)
    )


def read_bronze(spark: SparkSession, path: str) -> BronzeRead:
    """One snapshots row per (snapshot, product), one documents row per snapshot, one
    rejects row per unparseable object."""
    documents = _read_documents(spark, path)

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
        .select(
            "source_timestamp",
            "product_id",
            "product.buy_summary",
            "product.sell_summary",
            "product.quick_status",
        )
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


def _staged_parsed() -> Column:
    """A staged row is usable when it carries both a snapshot time and a product.

    An unparseable document yields neither. A document with a usable products map but a
    broken lastUpdated yields a product and no time, and is equally a reject.
    """
    return F.col("source_timestamp").isNotNull() & F.col("product_id").isNotNull()


def stage_bronze(spark: SparkSession, bronze_path: str, staging_path: str) -> None:
    """Parse every bronze object once and write the result as Parquet.

    Gzipped JSON is the most expensive thing this pipeline touches, and four consumers each
    paid the parse again: 83% of the batch was re-reading the same bytes. explode_outer is
    what makes a single pass enough, because it keeps an unparseable document as one row
    with a null product instead of dropping it, so the good rows and the rejects come out
    of the same scan rather than needing one each.
    """
    documents = _read_documents(spark, bronze_path)
    (
        documents.select(
            F.timestamp_millis("lastUpdated").alias("source_timestamp"),
            F.input_file_name().alias("object_key"),
            F.col(CORRUPT_COLUMN).alias("raw"),
            F.explode_outer("products").alias("product_id", "product"),
        )
        .select(
            "source_timestamp",
            "object_key",
            "raw",
            "product_id",
            "product.buy_summary",
            "product.sell_summary",
            "product.quick_status",
        )
        .write.mode("overwrite")
        .option("compression", "zstd")
        .parquet(staging_path)
    )


def read_staged(spark: SparkSession, staging_path: str) -> BronzeRead:
    """The same three grains as read_bronze, from Parquet instead of JSON."""
    staged = spark.read.parquet(staging_path)

    snapshots = staged.filter(_staged_parsed()).select(
        "source_timestamp", "product_id", "buy_summary", "sell_summary", "quick_status"
    )
    document_rows = (
        staged.filter(_staged_parsed())
        .groupBy("source_timestamp")
        .agg(F.count("*").alias("product_count"))
    )
    # One row per bad object, not per product: a document with a usable products map but no
    # lastUpdated explodes to a row per product, and all of them name the same object.
    rejects = staged.filter(~_staged_parsed()).select("object_key", "raw").distinct()
    return BronzeRead(snapshots, document_rows, rejects)
