"""Per-snapshot metadata.

sha256 and payload_bytes deliberately live in the BigQuery ops table rather than here: the
collector stopped writing a fetch-log object per run, so those are no longer available to a
Spark job reading the lake. This table carries only what the payload itself reveals.
"""

from datetime import datetime, timezone

from pyspark.sql import functions as F

from tests.builders import at, bazaar_payload, documents, entry, read_back, write_bronze

from silver.bronze import read_bronze
from silver.snapshots import encode_snapshots

BATCH_AT = datetime(2026, 9, 19, 3, 0, 0, tzinfo=timezone.utc)
LAST_UPDATED_MS = int(at(0).replace(tzinfo=timezone.utc).timestamp() * 1000)


def test_one_row_per_snapshot_counting_its_products(spark):
    document_rows = documents(spark, [(at(0), 2), (at(20), 1)])

    rows = sorted(
        encode_snapshots(document_rows, ingested_at=BATCH_AT).collect(),
        key=lambda r: r.source_timestamp,
    )

    assert [(r.source_timestamp, r.product_count) for r in rows] == [(at(0), 2), (at(20), 1)]
    assert rows[0].ingested_at == read_back(BATCH_AT)


def test_each_snapshot_records_the_gap_since_the_previous_one(spark):
    # The source publishes every 20s, so a larger gap means a snapshot was never captured.
    # Recording it per row makes gap detection a query rather than another table, and gaps
    # are a property of the snapshot sequence rather than of any product.
    document_rows = documents(spark, [(at(0), 1), (at(20), 1), (at(60), 1)])

    rows = sorted(
        encode_snapshots(document_rows, ingested_at=BATCH_AT).collect(),
        key=lambda r: r.source_timestamp,
    )

    assert [r.gap_before_seconds for r in rows] == [None, 20.0, 40.0]


def test_the_index_is_built_from_document_counts_not_from_exploded_products(spark, tmp_path):
    """The two paths must agree, because one replaced the other for speed alone.

    Grouping the exploded frame back down was correct but read every product row to produce
    one row per snapshot. Counting the map keys is the same number off the document grain.
    """
    for offset, products in ((0, ("DIAMOND", "EMERALD")), (20, ("DIAMOND",))):
        write_bronze(tmp_path, bazaar_payload(
            LAST_UPDATED_MS + offset * 1000,
            **{name: ([entry(100.0)], []) for name in products},
        ))
    bronze = read_bronze(spark, str(tmp_path))

    from_documents = encode_snapshots(bronze.documents, ingested_at=BATCH_AT)
    from_products = (
        bronze.snapshots.groupBy("source_timestamp").agg(F.count("*").alias("product_count"))
    )

    assert sorted(
        (r.source_timestamp, r.product_count) for r in from_documents.collect()
    ) == sorted((r.source_timestamp, r.product_count) for r in from_products.collect())
