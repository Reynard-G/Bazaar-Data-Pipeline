"""Per-snapshot metadata: one row per distinct source snapshot.

sha256 and payload_bytes are deliberately absent. The collector stopped writing a fetch-log
object per run (ADR-014), so those fields live in the BigQuery ops table and are not
available to a Spark job reading the lake. This table carries what the payload itself
reveals, and the two are joined on the snapshot timestamp when both are needed.
"""

from __future__ import annotations

from datetime import datetime

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from silver.timestamps import timestamp_literal


def encode_snapshots(documents: DataFrame, ingested_at: datetime) -> DataFrame:
    """Index one row per snapshot, from the document grain read_bronze already counted.

    gap_before_seconds turns gap detection into a query over this table rather than another
    table of its own, because a gap belongs to the snapshot sequence and not to any product.
    The window is bounded to the day so it neither collapses the batch onto one partition
    nor claims knowledge of a previous day the batch did not read; the first snapshot of a
    day therefore has no gap recorded.
    """
    day = Window.partitionBy(F.to_date("source_timestamp")).orderBy("source_timestamp")
    previous = F.lag("source_timestamp").over(day)
    gap_before = (F.unix_millis("source_timestamp") - F.unix_millis(previous)) / 1000.0

    return (
        documents.select(
            F.unix_millis("source_timestamp").alias("snapshot_id"),
            "source_timestamp",
            "product_count",
            gap_before.alias("gap_before_seconds"),
            timestamp_literal(ingested_at).alias("ingested_at"),
        )
    )
