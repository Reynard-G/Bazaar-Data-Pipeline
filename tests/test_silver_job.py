"""The batch job: read a day of bronze, build every silver table, write them."""

import gzip
from datetime import date, datetime, timezone

from tests.builders import bazaar_payload, entry, write_bronze, write_items

from silver.job import TABLES, build_silver, plan_run

BASE = datetime(2026, 9, 18, 10, 0, 0, tzinfo=timezone.utc)
BASE_MS = int(BASE.timestamp() * 1000)
CATALOG_MS = BASE_MS - 86_400_000
BATCH_AT = datetime(2026, 9, 19, 3, 0, 0)


def a_day_of_bronze(root):
    bronze, items = root / "bronze", root / "items"
    bronze.mkdir(parents=True)
    items.mkdir(parents=True)
    for offset, price in ((0, 100.0), (20, 100.0), (40, 101.0)):
        write_bronze(bronze, bazaar_payload(
            BASE_MS + offset * 1000,
            DIAMOND=([entry(price)], [entry(90.0)]),
            SHARD_KUUDRA=([], []),
        ))
    write_items(items, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}], CATALOG_MS)
    # One unparseable object. The batch must survive it and record it, not halt or drop it.
    (bronze / "1789740000000.json.gz").write_bytes(gzip.compress(b"{truncated", mtime=0))
    return str(bronze), str(items)


def contents(spark, output_root) -> dict:
    """Every row of every table, ordered, so equality compares content and not just counts."""
    return {
        table: sorted(str(row) for row in spark.read.parquet(f"{output_root}/{table}").collect())
        for table in TABLES
    }


def test_running_the_job_twice_reproduces_the_day_exactly(spark, tmp_path):
    """The Phase 3 exit criterion, end to end.

    Reprocessing must reproduce a day exactly, not merely produce the same row count. Any
    dependence on the wall clock, on batch composition or on non-deterministic ordering
    shows up here.
    """
    bronze, items = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")

    first_counts = build_silver(spark, bronze, items, output, ingested_at=BATCH_AT)
    first_contents = contents(spark, output)

    second_counts = build_silver(spark, bronze, items, output, ingested_at=BATCH_AT)
    second_contents = contents(spark, output)

    assert first_counts == second_counts
    assert first_contents == second_contents
    assert set(first_counts) == set(TABLES)
    assert all(count > 0 for count in first_counts.values()), first_counts
    # The malformed object is carried, not dropped, and does not stop the other tables.
    assert first_counts["rejects"] == 1


def test_the_cli_derives_paths_and_a_deterministic_timestamp_from_the_date():
    # ingested_at comes from the requested date, never the clock, so a rerun of an old day
    # stamps the same value it stamped the first time.
    plan = plan_run(["--date", "2026-09-19", "--lake", "gs://bucket"])

    assert plan.bronze_path == "gs://bucket/bronze/bazaar/dt=2026-09-19"
    assert plan.items_path == "gs://bucket/bronze/items"
    assert plan.output_root == "gs://bucket/silver"
    assert plan.ingested_at == datetime(2026, 9, 19, 0, 0, 0)


def test_the_date_defaults_to_yesterday_so_a_daily_trigger_builds_a_complete_day():
    # A scheduled run fires early on day N+1 and must build day N. Defaulting to today
    # would build a day still in progress and then never revisit it.
    plan = plan_run(["--lake", "gs://bucket"], today=date(2026, 9, 20))

    assert plan.bronze_path == "gs://bucket/bronze/bazaar/dt=2026-09-19"
    assert plan.ingested_at == datetime(2026, 9, 19, 0, 0, 0)
