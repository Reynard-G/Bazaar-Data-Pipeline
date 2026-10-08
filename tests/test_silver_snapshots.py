"""Per-snapshot metadata.

sha256 and payload_bytes deliberately live in the BigQuery ops table rather than here: the
collector stopped writing a fetch-log object per run, so those are no longer available to a
batch reading the lake. This table carries only what the payload itself reveals.
"""

from datetime import date, datetime, timezone

from tests.builders import at, collect, documents

from silver.snapshots import encode_snapshots

BATCH_DATE = date(2026, 9, 18)


def test_one_row_per_snapshot_counting_its_products(con):
    document_rows = documents(con, [(at(0), 2), (at(20), 1)])

    rows = sorted(collect(encode_snapshots(document_rows, batch_date=BATCH_DATE)), key=lambda r: r.source_timestamp)

    assert [(r.source_timestamp, r.product_count) for r in rows] == [(at(0), 2), (at(20), 1)]
    assert rows[0].batch_date == BATCH_DATE
    assert rows[0].snapshot_id == 1789725600000


def test_each_snapshot_records_the_gap_since_the_previous_one(con):
    # The source publishes every 20s, so a larger gap means a snapshot was never captured.
    # Recording it per row makes gap detection a query rather than another table, and gaps
    # are a property of the snapshot sequence rather than of any product.
    document_rows = documents(con, [(at(0), 1), (at(20), 1), (at(60), 1)])

    rows = sorted(collect(encode_snapshots(document_rows, batch_date=BATCH_DATE)), key=lambda r: r.source_timestamp)

    assert [r.gap_before_seconds for r in rows] == [None, 20.0, 40.0]


def test_the_first_snapshot_of_a_utc_day_records_no_gap(con):
    # A batch reads one UTC day and claims no knowledge of the one before. These two
    # snapshots straddle UTC midnight but share a day in Chicago, where the session runs.
    last_of_day = datetime(2026, 9, 18, 23, 59, 40, tzinfo=timezone.utc)
    first_of_next = datetime(2026, 9, 19, 0, 0, 0, tzinfo=timezone.utc)
    document_rows = documents(con, [(last_of_day, 1), (first_of_next, 1)])

    rows = sorted(collect(encode_snapshots(document_rows, batch_date=BATCH_DATE)), key=lambda r: r.source_timestamp)

    assert [r.gap_before_seconds for r in rows] == [None, None]
