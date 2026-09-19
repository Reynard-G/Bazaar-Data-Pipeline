"""The bronze-to-silver batch: read raw objects, build every table, write them.

Everything that could vary between runs is passed in rather than read from the clock, so
reprocessing a day reproduces it exactly instead of merely producing the same row count.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from typing import NamedTuple

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from silver.bronze import read_bronze
from silver.checks import check_level_order, check_quotes
from silver.depth import encode_depth
from silver.products import build_product_dimension, read_items
from silver.quotes import encode_quotes
from silver.snapshots import encode_snapshots
from silver.write import write_depth, write_partitioned, write_quotes

TABLES = ("depth", "quotes", "snapshots", "dim_products", "exceptions", "rejects")


def build_silver(
    spark: SparkSession,
    bronze_path: str,
    items_path: str,
    output_root: str,
    ingested_at: datetime,
) -> dict[str, int]:
    """Build every silver table and return the row count written to each."""
    bronze = read_bronze(spark, bronze_path)
    snapshot_rows = bronze.snapshots.cache()

    depth = encode_depth(snapshot_rows)
    quotes = encode_quotes(snapshot_rows)
    snapshots = encode_snapshots(snapshot_rows, ingested_at=ingested_at)

    traded = snapshot_rows.select("product_id").distinct()
    products = build_product_dimension(traded, read_items(spark, items_path), ingested_at)

    # One exceptions table, three sources. Everything anomalous is recorded rather than
    # dropped, and the gold layer excludes it deliberately.
    exceptions = (
        products.exceptions.unionByName(check_quotes(quotes, ingested_at))
        .unionByName(check_level_order(depth, ingested_at))
        .cache()
    )

    write_depth(depth, f"{output_root}/depth")
    write_quotes(quotes, f"{output_root}/quotes")
    write_partitioned(
        _with_date(snapshots, "source_timestamp"),
        f"{output_root}/snapshots",
        ["dt"],
        sort_by=["source_timestamp"],
    )
    write_partitioned(
        _with_date(exceptions, "detected_at"),
        f"{output_root}/exceptions",
        ["dt"],
        sort_by=["product_id"],
    )
    # The dimension is current state rebuilt from every catalogue version, not a daily slice,
    # so it is replaced whole rather than by partition.
    _write_whole(products.dimension, f"{output_root}/dim_products")
    _write_whole(bronze.rejects, f"{output_root}/rejects")

    return {
        "depth": depth.count(),
        "quotes": quotes.count(),
        "snapshots": snapshots.count(),
        "dim_products": products.dimension.count(),
        "exceptions": exceptions.count(),
        "rejects": bronze.rejects.count(),
    }


def _with_date(frame: DataFrame, column: str) -> DataFrame:
    return frame.withColumn("dt", F.date_format(column, "yyyy-MM-dd"))


def _write_whole(frame: DataFrame, path: str) -> None:
    frame.write.mode("overwrite").option("compression", "zstd").parquet(path)


class RunPlan(NamedTuple):
    bronze_path: str
    items_path: str
    output_root: str
    ingested_at: datetime


def plan_run(argv: list[str] | None = None) -> RunPlan:
    """Resolve one day's paths and its logical timestamp.

    ingested_at is derived from the requested date rather than read from the clock, so a
    rerun of an old day stamps the same value it stamped the first time. Without that, every
    reprocess would rewrite ingested_at and the exit criterion would be unmeetable.
    """
    parser = argparse.ArgumentParser(prog="silver", description="Build silver from bronze for one day.")
    parser.add_argument("--date", required=True, help="UTC day to build, YYYY-MM-DD")
    parser.add_argument("--lake", required=True, help="Lake root, e.g. gs://bucket")
    arguments = parser.parse_args(argv)

    day = datetime.strptime(arguments.date, "%Y-%m-%d")
    lake = arguments.lake.rstrip("/")
    return RunPlan(
        bronze_path=f"{lake}/bronze/bazaar/dt={arguments.date}",
        items_path=f"{lake}/bronze/items",
        output_root=f"{lake}/silver",
        ingested_at=day,
    )


def main(argv: list[str] | None = None) -> int:
    plan = plan_run(argv)
    spark = SparkSession.builder.appName("bazaar-silver").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        counts = build_silver(
            spark, plan.bronze_path, plan.items_path, plan.output_root, plan.ingested_at
        )
    finally:
        spark.stop()

    print(json.dumps({"severity": "INFO", "message": "silver build complete", **counts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
