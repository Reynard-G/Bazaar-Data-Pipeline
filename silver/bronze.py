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
    """Both halves of a read. Nothing is dropped: what fails to parse lands in rejects."""

    snapshots: DataFrame
    rejects: DataFrame


def read_bronze(spark: SparkSession, path: str) -> BronzeRead:
    """One snapshots row per (snapshot, product); one rejects row per unparseable object."""
    documents = (
        spark.read.schema(BRONZE_SCHEMA)
        .option("multiLine", "true")
        .option("columnNameOfCorruptRecord", CORRUPT_COLUMN)
        .json(path)
        # Spark refuses to query a JSON source whose referenced columns are only the corrupt
        # record column, so the frame is materialised before it is split.
        .cache()
    )

    snapshots = (
        documents.filter(F.col(CORRUPT_COLUMN).isNull())
        .select(
            F.timestamp_millis("lastUpdated").alias("source_timestamp"),
            F.explode("products").alias("product_id", "product"),
        )
        .select("source_timestamp", "product_id", "product.buy_summary", "product.sell_summary")
    )
    rejects = documents.filter(F.col(CORRUPT_COLUMN).isNotNull()).select(
        F.input_file_name().alias("object_key"), F.col(CORRUPT_COLUMN).alias("raw")
    )
    return BronzeRead(snapshots, rejects)
