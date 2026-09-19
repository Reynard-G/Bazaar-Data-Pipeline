"""Partitioned Parquet output for the silver tables."""

from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

# Sized so a partition lands in the tens of megabytes rather than the hundreds of kilobytes
# Spark's default shuffle partitioning produces. Measured at roughly 1.7 compressed bytes
# per depth row, so this is a few megabytes of Parquet per file. It is an upper bound, not a
# target: the file count tracks write parallelism, which is why the sort matters more.
MAX_RECORDS_PER_FILE = 2_000_000


def _write_partitioned(frame: DataFrame, path: str, partitions: list[str]) -> None:
    """Replace only the partitions present in this frame.

    Dynamic partition overwrite is what makes reprocessing safe: the static default would
    delete every partition already written, so correcting one hour would destroy the rest of
    the day. Sorting by product_id within the partition gives Parquet dictionary encoding
    long runs and lets row-group statistics skip blocks on product filters.
    """
    frame.sparkSession.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
    (
        frame.sortWithinPartitions(*partitions, "product_id")
        .write.mode("overwrite")
        .partitionBy(*partitions)
        .option("compression", "zstd")
        .option("maxRecordsPerFile", MAX_RECORDS_PER_FILE)
        .parquet(path)
    )


def write_depth(depth: DataFrame, path: str) -> None:
    """Hourly partitions. No validity interval crosses an hour, so each one is complete."""
    partitioned = depth.withColumn("dt", F.date_format("valid_from", "yyyy-MM-dd")).withColumn(
        "hr", F.date_format("valid_from", "HH")
    )
    _write_partitioned(partitioned, path, ["dt", "hr"])


def write_quotes(quotes: DataFrame, path: str) -> None:
    """Daily partitions. One narrow row per product per snapshot, so an hourly grain would
    split a day into slices too small to be worth their own metadata."""
    partitioned = quotes.withColumn("dt", F.date_format("source_timestamp", "yyyy-MM-dd"))
    _write_partitioned(partitioned, path, ["dt"])
