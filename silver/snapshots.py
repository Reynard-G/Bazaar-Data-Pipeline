"""Per-snapshot metadata: one row per distinct source snapshot.

sha256 and payload_bytes are in the BigQuery ops table instead, because the collector writes no
fetch-log object per run (ADR-014). The two join on the snapshot timestamp.
"""

from __future__ import annotations

from datetime import date

from duckdb import DuckDBPyRelation

from silver.timestamps import date_literal, utc_day


def encode_snapshots(documents: DuckDBPyRelation, batch_date: date) -> DuckDBPyRelation:
    """Index one row per snapshot, from the product counts stage_bronze gives per snapshot.

    The window is bounded to the UTC day, so the first snapshot of a day has no gap recorded: the
    batch did not read the day before.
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
