"""Per-snapshot metadata.

sha256 and payload_bytes deliberately live in the BigQuery ops table rather than here: the
collector stopped writing a fetch-log object per run, so those are no longer available to a
Spark job reading the lake. This table carries only what the payload itself reveals.
"""

from datetime import datetime

from tests.builders import at, level, snapshots

from silver.snapshots import encode_snapshots

BATCH_AT = datetime(2026, 9, 19, 3, 0, 0)


def test_one_row_per_snapshot_counting_its_products(spark):
    product_rows = snapshots(spark, [
        (at(0), "DIAMOND", [level(100.0)], []),
        (at(0), "EMERALD", [level(5.0)], []),
        (at(20), "DIAMOND", [level(101.0)], []),
    ])

    rows = sorted(
        encode_snapshots(product_rows, ingested_at=BATCH_AT).collect(),
        key=lambda r: r.source_timestamp,
    )

    assert [(r.source_timestamp, r.product_count) for r in rows] == [(at(0), 2), (at(20), 1)]
    assert rows[0].ingested_at == BATCH_AT


def test_each_snapshot_records_the_gap_since_the_previous_one(spark):
    # The source publishes every 20s, so a larger gap means a snapshot was never captured.
    # Recording it per row makes gap detection a query rather than another table, and gaps
    # are a property of the snapshot sequence rather than of any product.
    product_rows = snapshots(spark, [
        (at(0), "DIAMOND", [level(100.0)], []),
        (at(20), "DIAMOND", [level(101.0)], []),
        (at(60), "DIAMOND", [level(102.0)], []),
    ])

    rows = sorted(
        encode_snapshots(product_rows, ingested_at=BATCH_AT).collect(),
        key=lambda r: r.source_timestamp,
    )

    assert [r.gap_before_seconds for r in rows] == [None, 20.0, 40.0]
