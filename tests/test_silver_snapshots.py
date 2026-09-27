"""Per-snapshot metadata.

sha256 and payload_bytes deliberately live in the BigQuery ops table rather than here: the
collector stopped writing a fetch-log object per run, so those are no longer available to a
Spark job reading the lake. This table carries only what the payload itself reveals.
"""

from datetime import date

from tests.builders import at, documents

from silver.snapshots import encode_snapshots

BATCH_DATE = date(2026, 9, 18)


def test_one_row_per_snapshot_counting_its_products(spark):
    document_rows = documents(spark, [(at(0), 2), (at(20), 1)])

    rows = sorted(
        encode_snapshots(document_rows, batch_date=BATCH_DATE).collect(),
        key=lambda r: r.source_timestamp,
    )

    assert [(r.source_timestamp, r.product_count) for r in rows] == [(at(0), 2), (at(20), 1)]
    assert rows[0].batch_date == BATCH_DATE


def test_each_snapshot_records_the_gap_since_the_previous_one(spark):
    # The source publishes every 20s, so a larger gap means a snapshot was never captured.
    # Recording it per row makes gap detection a query rather than another table, and gaps
    # are a property of the snapshot sequence rather than of any product.
    document_rows = documents(spark, [(at(0), 1), (at(20), 1), (at(60), 1)])

    rows = sorted(
        encode_snapshots(document_rows, batch_date=BATCH_DATE).collect(),
        key=lambda r: r.source_timestamp,
    )

    assert [r.gap_before_seconds for r in rows] == [None, 20.0, 40.0]
