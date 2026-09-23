"""The bronze-to-silver batch: read raw objects, build every table, write them.

Everything that could vary between runs is passed in rather than read from the clock, so
reprocessing a day reproduces it exactly instead of merely producing the same row count.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from silver.bronze import read_staged, stage_bronze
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
    day: date,
) -> dict[str, int]:
    """Build every silver table and return the row count written to each.

    Bronze is gzipped JSON and every read of it pays the parse again, which dominated this
    job: even after the consumers were cut from thirteen to four, 83% of the batch was
    still re-reading the same bytes. It is parsed once into staged Parquet and everything
    else, including the four table builds, reads that.

    Each table is then written and read back as Parquet for anything downstream, so the
    checks, the product dimension and the row counts all run against columnar output rather
    than recomputing their lineage.
    """
    staging_path = f"{output_root}/_staging/dt={day.isoformat()}"
    stage_bronze(spark, bronze_path, staging_path)
    bronze = read_staged(spark, staging_path)

    write_depth(encode_depth(bronze.snapshots), f"{output_root}/depth")
    write_quotes(encode_quotes(bronze.snapshots), f"{output_root}/quotes")
    write_partitioned(
        _with_date(encode_snapshots(bronze.documents, ingested_at), "source_timestamp"),
        f"{output_root}/snapshots",
        ["dt"],
        sort_by=["source_timestamp"],
    )
    write_partitioned(
        _for_day(bronze.rejects, day), f"{output_root}/rejects", ["dt"], sort_by=["object_key"]
    )

    depth = _day_of(spark, f"{output_root}/depth", day)
    quotes = _day_of(spark, f"{output_root}/quotes", day)

    # Every product quoted today, taken from the written table rather than from bronze:
    # encode_quotes keeps one row per product per snapshot including the empty books, so
    # the distinct set is the same one the exploded frame would give.
    traded = quotes.select("product_id").distinct()
    dimension = build_product_dimension(
        traded, read_items(spark, items_path, through=day), ingested_at
    )

    # Everything anomalous in the books is recorded rather than dropped, and the gold layer
    # excludes it deliberately. A product absent from the catalogue is not an anomaly: the
    # dimension carries it as is_bazaar_native.
    exceptions = check_quotes(quotes, ingested_at).unionByName(
        check_level_order(quotes, ingested_at)
    )

    write_partitioned(
        _with_date(exceptions, "detected_at"),
        f"{output_root}/exceptions",
        ["dt"],
        sort_by=["product_id"],
    )
    # The dimension is the catalogue as this day knew it, so it is a daily slice like the
    # rest. Replacing it whole meant rebuilding a past day narrowed the entire table to the
    # products that traded on it, dropping everything first seen afterwards. Current state
    # is the newest partition, never the table read whole.
    write_partitioned(
        _for_day(dimension, day),
        f"{output_root}/dim_products",
        ["dt"],
        sort_by=["product_id"],
    )

    counts = {
        "depth": depth.count(),
        "quotes": quotes.count(),
        "snapshots": _day_of(spark, f"{output_root}/snapshots", day).count(),
        "dim_products": _day_of(spark, f"{output_root}/dim_products", day).count(),
        "exceptions": _count_day(spark, f"{output_root}/exceptions", ingested_at.date()),
        "rejects": _count_day(spark, f"{output_root}/rejects", day),
    }
    # Counted off the written partitions before this point: counting the frames instead
    # would re-execute their lineage, and after staging is gone that lineage is unreadable.
    _remove(spark, staging_path)
    return counts


def _filesystem(spark: SparkSession, path: str):
    """The Hadoop path and its filesystem.

    Spark exposes no public filesystem API, so anything that has to look at the lake as
    files rather than as tables goes through the Hadoop one the session already holds.
    """
    location = spark._jvm.org.apache.hadoop.fs.Path(path)
    return location, location.getFileSystem(spark._jsc.hadoopConfiguration())


def _remove(spark: SparkSession, path: str) -> None:
    """Drop the staged parse now that every table is written."""
    location, filesystem = _filesystem(spark, path)
    filesystem.delete(location, True)


def _count_day(spark: SparkSession, path: str, day: date) -> int:
    """Rows written for one day, or zero where the day wrote no partition at all.

    Dynamic partition overwrite writes no directory for a frame with no rows, and a clean
    day rejects nothing and may raise no exceptions, so an absent partition means exactly
    that nothing was recorded. Reading it as a table would fail instead.
    """
    partition = f"{path}/dt={day.isoformat()}"
    location, filesystem = _filesystem(spark, partition)
    if not filesystem.exists(location):
        return 0
    return spark.read.parquet(partition).count()


def _day_of(spark: SparkSession, path: str, day: date) -> DataFrame:
    """One day's partitions of a written table.

    The partition directory is read directly rather than filtering the table root. Reading
    the root makes Spark infer a single schema across every partition, so a column added
    today fails to resolve against files written before it existed, and the whole build
    stops. It is also cheaper: no listing of days this run does not touch, which keeps the
    cost flat as the table grows.
    """
    return spark.read.parquet(f"{path}/dt={day.isoformat()}")


def _with_date(frame: DataFrame, column: str) -> DataFrame:
    return frame.withColumn("dt", F.date_format(column, "yyyy-MM-dd"))


def _for_day(frame: DataFrame, day: date) -> DataFrame:
    """Partition a table that carries no timestamp of its own by the day that built it."""
    return frame.withColumn("dt", F.lit(day.isoformat()))


class RunPlan(NamedTuple):
    bronze_path: str
    items_path: str
    output_root: str
    ingested_at: datetime
    day: date


def plan_run(argv: list[str] | None = None, today: date | None = None) -> RunPlan:
    """Resolve one day's paths and its logical timestamp.

    ingested_at is derived from the requested date rather than read from the clock, so a
    rerun of an old day stamps the same value it stamped the first time. Without that, every
    reprocess would rewrite ingested_at and the exit criterion would be unmeetable.
    """
    parser = argparse.ArgumentParser(prog="silver", description="Build silver from bronze for one day.")
    parser.add_argument(
        "--date",
        help="UTC day to build, YYYY-MM-DD. Defaults to yesterday, the most recent complete day.",
    )
    parser.add_argument("--lake", required=True, help="Lake root, e.g. gs://bucket")
    arguments = parser.parse_args(argv)

    # A scheduled run fires early on day N+1 and must build day N. Defaulting to today would
    # build a day still in progress and then never revisit it.
    requested = arguments.date or str((today or datetime.now(timezone.utc).date()) - timedelta(days=1))
    day = datetime.strptime(requested, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    lake = arguments.lake.rstrip("/")
    return RunPlan(
        bronze_path=f"{lake}/bronze/bazaar/dt={requested}",
        items_path=f"{lake}/bronze/items",
        output_root=f"{lake}/silver",
        ingested_at=day,
        day=day.date(),
    )


def main(argv: list[str] | None = None) -> int:
    plan = plan_run(argv)
    spark = (
        SparkSession.builder.appName("bazaar-silver")
        .master(os.environ.get("SPARK_MASTER", "local[*]"))
        .config("spark.sql.session.timeZone", "UTC")
        # Spark cannot read gs:// without the Hadoop GCS connector. On Cloud Run the
        # metadata server supplies the job's own identity, so no key material is involved.
        .config("spark.hadoop.fs.gs.impl", "com.google.cloud.hadoop.fs.gcs.GoogleHadoopFileSystem")
        .config(
            "spark.hadoop.fs.AbstractFileSystem.gs.impl",
            "com.google.cloud.hadoop.fs.gcs.GoogleHadoopFS",
        )
        .config("spark.hadoop.google.cloud.auth.service.account.enable", "true")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    started = time.monotonic()
    try:
        counts = build_silver(
            spark,
            plan.bronze_path,
            plan.items_path,
            plan.output_root,
            plan.ingested_at,
            plan.day,
        )
    finally:
        spark.stop()

    print(
        json.dumps(
            {
                "severity": "INFO",
                "message": "silver build complete",
                "date": plan.ingested_at.strftime("%Y-%m-%d"),
                "elapsed_seconds": round(time.monotonic() - started, 1),
                **counts,
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
