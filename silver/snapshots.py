"""Per-snapshot metadata: one row per distinct source snapshot.

sha256 and payload_bytes are deliberately absent. The collector stopped writing a fetch-log
object per run (ADR-014), so those fields live in the BigQuery ops table and are not
available to a batch reading the lake. This table carries what the payload itself reveals,
and the two are joined on the snapshot timestamp when both are needed.
"""

from __future__ import annotations

from datetime import date

from duckdb import DuckDBPyRelation

from silver.timestamps import date_literal, utc_day


def encode_snapshots(documents: DuckDBPyRelation, batch_date: date) -> DuckDBPyRelation:
    """Index one row per snapshot, from the product counts stage_bronze gives per snapshot.

    gap_before_seconds turns gap detection into a query over this table rather than another
    table of its own, because a gap belongs to the snapshot sequence and not to any product.
    The window is bounded to the UTC day so it never claims knowledge of a previous day the
    batch did not read; the first snapshot of a day therefore has no gap recorded.
    """
    return documents.query("documents", f"""
        SELECT
          epoch_ms(source_timestamp) AS snapshot_id,
          source_timestamp,
          product_count,
          (epoch_ms(source_timestamp) - lag(epoch_ms(source_timestamp)) OVER day)::DOUBLE / 1000
            AS gap_before_seconds,
          {date_literal(batch_date)} AS batch_date
        FROM documents
        WINDOW day AS (PARTITION BY {utc_day("source_timestamp")} ORDER BY source_timestamp)
    """)
