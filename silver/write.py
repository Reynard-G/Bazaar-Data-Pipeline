"""Partitioned Parquet output for the silver tables."""

from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

# Sized so a partition lands in the tens of megabytes rather than the hundreds of kilobytes
# Spark's default shuffle partitioning produces. Measured at roughly 2.4 compressed bytes
# per depth row, so this is about 5 MB of Parquet per file.
MAX_RECORDS_PER_FILE = 2_000_000


def write_depth(depth: DataFrame, path: str) -> None:
    """Write hourly partitions, replacing only the hours present in this frame.

    Dynamic partition overwrite is what makes reprocessing safe: the static default would
    delete every hour already written, so correcting one hour would destroy the rest of the
    day. Sorting by product_id within the partition gives Parquet dictionary encoding long
    runs and lets row-group statistics skip blocks on product filters.
    """
    partitioned = depth.withColumn("dt", F.date_format("valid_from", "yyyy-MM-dd")).withColumn(
        "hr", F.date_format("valid_from", "HH")
    )
    partitioned.sparkSession.conf.set("spark.sql.sources.partitionOverwriteMode", "dynamic")
    (
        partitioned.sortWithinPartitions("dt", "hr", "product_id")
        .write.mode("overwrite")
        .partitionBy("dt", "hr")
        .option("compression", "zstd")
        .option("maxRecordsPerFile", MAX_RECORDS_PER_FILE)
        .parquet(path)
    )
