"""The batch job: read a day of bronze, build every silver table, write them."""

import gzip
from datetime import date, datetime, timezone
from pathlib import Path

from tests.builders import (
    COLE,
    DIAZ,
    bazaar_payload,
    election_payload,
    entry,
    write_bronze,
    write_election,
    write_items,
)

from silver.job import TABLES, _day_of, build_silver, completion_record, plan_run

BASE = datetime(2026, 9, 18, 10, 0, 0, tzinfo=timezone.utc)
BASE_MS = int(BASE.timestamp() * 1000)
CATALOG_MS = BASE_MS - 86_400_000
DAY = date(2026, 9, 18)


def a_day_of_bronze(root):
    bronze, items, election = root / "bronze", root / "items", root / "election"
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
    write_election(election / "hr=10", election_payload(BASE_MS + 600_000, DIAZ, COLE))
    return str(bronze), str(items), str(election)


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
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")

    first_counts = build_silver(spark, bronze, items, election, output, day=DAY)
    first_contents = contents(spark, output)

    second_counts = build_silver(spark, bronze, items, election, output, day=DAY)
    second_contents = contents(spark, output)

    assert first_counts == second_counts
    assert first_contents == second_contents
    assert set(first_counts) == set(TABLES)
    assert all(count > 0 for count in first_counts.values()), first_counts
    # The malformed object is carried, not dropped, and does not stop the other tables.
    assert first_counts["rejects"] == 1


def test_the_cli_derives_paths_and_the_day_from_the_date():
    # The day comes from the requested date, never the clock, so a rerun of an old day
    # stamps the same batch_date it stamped the first time.
    plan = plan_run(["--date", "2026-09-19", "--lake", "gs://bucket"])

    assert plan.bronze_path == "gs://bucket/bronze/bazaar/dt=2026-09-19"
    assert plan.items_path == "gs://bucket/bronze/items"
    assert plan.election_path == "gs://bucket/bronze/election/dt=2026-09-19"
    assert plan.output_root == "gs://bucket/silver"
    assert plan.day == date(2026, 9, 19)


def test_the_date_defaults_to_yesterday_so_a_daily_trigger_builds_a_complete_day():
    # A scheduled run fires early on day N+1 and must build day N. Defaulting to today
    # would build a day still in progress and then never revisit it.
    plan = plan_run(["--lake", "gs://bucket"], today=date(2026, 9, 20))

    assert plan.bronze_path == "gs://bucket/bronze/bazaar/dt=2026-09-19"
    assert plan.day == date(2026, 9, 19)


def test_the_completion_record_carries_the_counts_and_the_measured_memory():
    # The line the rejects alert matches on, now also the exact memory peak: Cloud Run's own
    # metric samples once a minute and misses this job's two-minute peak.
    record = completion_record(
        date(2026, 9, 19), 528.24, {"quotes": 9378993, "rejects": 0},
        {"memory_peak_gib": 13.6, "shmem_at_peak_gib": 4.0},
    )

    assert record == {
        "severity": "INFO",
        "message": "silver build complete",
        "date": "2026-09-19",
        "elapsed_seconds": 528.2,
        "quotes": 9378993,
        "rejects": 0,
        "memory_peak_gib": 13.6,
        "shmem_at_peak_gib": 4.0,
    }


def a_second_day_of_bronze(root):
    """The day after a_day_of_bronze, written to its own bronze directory.

    It trades a product the first day never saw, and nothing in it is malformed: a later
    day introducing a product is the ordinary case, and a day without rejects is every
    production day so far.
    """
    bronze, items, election = root / "bronze_next", root / "items", root / "election_next"
    bronze.mkdir(parents=True)
    next_day_ms = BASE_MS + 86_400_000
    for offset in (0, 20):
        write_bronze(bronze, bazaar_payload(
            next_day_ms + offset * 1000,
            DIAMOND=([entry(100.0)], [entry(90.0)]),
            SHARD_KUUDRA=([], []),
            ENCHANTED_DIAMOND=([entry(1600.0)], [entry(1500.0)]),
        ))
    write_election(election / "hr=10", election_payload(next_day_ms + 600_000, DIAZ, COLE))
    return str(bronze), str(items), str(election)


def test_counts_describe_the_day_built_not_every_day_in_the_table(spark, tmp_path):
    """Row counts are read back from the written partitions, so they must be filtered.

    Reading a partitioned table whole would report the running total of every day ever
    built, and would re-read the entire table to do it. The number belongs to this run.
    """
    output = str(tmp_path / "silver")
    first_bronze, items, first_election = a_day_of_bronze(tmp_path)
    build_silver(spark, first_bronze, items, first_election, output, day=date(2026, 9, 18))

    second_bronze, _, second_election = a_second_day_of_bronze(tmp_path)
    counts = build_silver(spark, second_bronze, items, second_election, output, day=date(2026, 9, 19))

    second_day = spark.read.parquet(f"{output}/quotes").filter("dt = '2026-09-19'")
    assert counts["quotes"] == second_day.count()
    assert counts["snapshots"] == 2
    # Both days are still on disk; only the reported numbers are scoped to this run.
    assert spark.read.parquet(f"{output}/quotes").count() > counts["quotes"]


def test_a_partition_is_read_back_with_its_own_columns_not_an_older_ones(spark, tmp_path):
    """Adding a column must not be blocked by partitions written before it existed.

    Reading the table root makes Spark infer one schema for every partition, so a column
    added today resolves against a file from last week and the build fails outright. The
    partition just written is read directly instead.
    """
    table = str(tmp_path / "t")
    spark.createDataFrame([("2026-09-17", 1)], "dt string, before int").write.partitionBy(
        "dt"
    ).parquet(table)
    spark.createDataFrame([("2026-09-18", 1, 2)], "dt string, before int, added int").write.mode(
        "append"
    ).partitionBy("dt").parquet(table)

    frame = _day_of(spark, table, date(2026, 9, 18))

    assert "added" in frame.columns
    assert [r.added for r in frame.collect()] == [2]


def test_the_staged_parse_is_removed_once_the_day_is_built(spark, tmp_path):
    """Staging is a means, not a layer.

    It holds a columnar copy of a whole day of bronze, which is on the order of a gigabyte,
    so leaving it behind would roughly double what the lake stores to save time the next
    run does not spend.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = tmp_path / "silver"

    counts = build_silver(spark, bronze, items, election, str(output), day=DAY)

    assert counts["rejects"] == 1
    assert not (output / "_staging" / f"dt={DAY}").exists()


def test_rejects_from_an_earlier_day_survive_a_later_build(spark, tmp_path):
    """The table whose purpose is to lose nothing has to retain across days.

    Written whole, every daily run replaced it with that day's rejects, and a day with
    none replaced it with nothing. Every production run so far has been clean, so the
    defect destroyed no data before it was found.
    """
    output = str(tmp_path / "silver")
    first_bronze, items, first_election = a_day_of_bronze(tmp_path)
    build_silver(spark, first_bronze, items, first_election, output, day=DAY)

    second_bronze, _, second_election = a_second_day_of_bronze(tmp_path)
    counts = build_silver(spark, second_bronze, items, second_election, output, day=date(2026, 9, 19))

    assert counts["rejects"] == 0
    kept = spark.read.parquet(f"{output}/rejects").collect()
    assert [(str(row.dt), row.object_key.rsplit("/", 1)[-1]) for row in kept] == [
        ("2026-09-18", "1789740000000.json.gz")
    ]


def a_clean_day_of_bronze(root):
    """A day with nothing anomalous in it: one catalogued product whose book is always
    two-sided, ordered and uncrossed, on a day before the election was collected: its
    election directory is never created."""
    bronze, items, election = root / "bronze_clean", root / "items_clean", root / "election_clean"
    bronze.mkdir(parents=True)
    items.mkdir(parents=True)
    for offset in (0, 20):
        write_bronze(bronze, bazaar_payload(
            BASE_MS + offset * 1000, DIAMOND=([entry(100.0)], [entry(90.0)])
        ))
    write_items(items, [{"id": "DIAMOND", "name": "Diamond", "tier": "COMMON"}], CATALOG_MS)
    return str(bronze), str(items), str(election)


def test_a_day_with_no_exceptions_reports_zero_rather_than_failing(spark, tmp_path):
    """Dynamic partition overwrite writes no directory for a frame with no rows.

    The exceptions count read that day's partition back directly, so a clean day failed
    after every table had already been written, the same trap the rejects count avoids.
    """
    bronze, items, election = a_clean_day_of_bronze(tmp_path)

    counts = build_silver(spark, bronze, items, election, str(tmp_path / "silver"), day=DAY)

    assert counts["exceptions"] == 0


def test_an_uncatalogued_product_is_kept_in_the_dimension_not_raised_as_an_exception(
    spark, tmp_path
):
    """Half the market is permanently absent from the items catalogue.

    Raising each such product as an exception wrote 1,171 identical rows every day for a
    condition that never changes, while the dimension already records it for every day as
    is_bazaar_native.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")

    build_silver(spark, bronze, items, election, output, day=DAY)

    exceptions = _day_of(spark, f"{output}/exceptions", DAY).collect()
    assert {(row.product_id, row.exception_type) for row in exceptions} == {
        ("SHARD_KUUDRA", "ZERO_VOLUME")
    }
    dimension = _day_of(spark, f"{output}/dim_products", DAY).collect()
    assert {row.product_id: row.is_bazaar_native for row in dimension} == {
        "DIAMOND": False,
        "SHARD_KUUDRA": True,
    }


def test_snapshots_and_exceptions_carry_the_day_built_as_batch_date(spark, tmp_path):
    """The day a batch built, stored in the rows as well as in each partition's name.

    It was a midnight timestamp named ingested_at and detected_at, which read as an event
    time: a 23:59 snapshot claimed to be ingested at 00:00 the same day. Exceptions were
    partitioned by it rather than by the day built, so the two could disagree.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")

    build_silver(spark, bronze, items, election, output, day=DAY)

    for table in ("snapshots", "exceptions", "election"):
        rows = _day_of(spark, f"{output}/{table}", DAY).collect()
        assert rows and {row.batch_date for row in rows} == {DAY}, table


def test_rebuilding_a_past_day_keeps_products_first_traded_later(spark, tmp_path):
    """The dimension was replaced whole from one day's traded products.

    Rebuilding a past day therefore narrowed the whole dimension to the products that
    traded on it, silently dropping every product first seen afterwards from a table the
    gold layer joins against.
    """
    output = str(tmp_path / "silver")
    first_bronze, items, first_election = a_day_of_bronze(tmp_path)
    build_silver(spark, first_bronze, items, first_election, output, day=DAY)
    second_bronze, _, second_election = a_second_day_of_bronze(tmp_path)
    build_silver(spark, second_bronze, items, second_election, output, day=date(2026, 9, 19))

    build_silver(spark, first_bronze, items, first_election, output, day=DAY)

    dimension = spark.read.parquet(f"{output}/dim_products")
    assert "ENCHANTED_DIAMOND" in {row.product_id for row in dimension.collect()}


def test_a_rebuild_reproduces_the_dimension_the_day_first_produced(spark, tmp_path):
    """The catalogue keeps growing, so an unbounded read of it is not replayable.

    read_items took every version ever fetched, so rebuilding a past day attached
    catalogue versions that did not exist on it and produced more rows than the original
    run. The exit criterion is that a rebuilt day is identical, not merely similar.
    """
    output = str(tmp_path / "silver")
    bronze, items, election = a_day_of_bronze(tmp_path)
    build_silver(spark, bronze, items, election, output, day=DAY)
    original = sorted(str(row) for row in _day_of(spark, f"{output}/dim_products", DAY).collect())

    # The catalogue gains a version two days after the day being rebuilt.
    write_items(tmp_path / "items", [
        {"id": "DIAMOND", "name": "Diamond", "tier": "UNCOMMON"}
    ], BASE_MS + 2 * 86_400_000)
    build_silver(spark, bronze, items, election, output, day=DAY)

    rebuilt = sorted(str(row) for row in _day_of(spark, f"{output}/dim_products", DAY).collect())
    assert rebuilt == original


def test_a_day_before_the_election_was_collected_records_zero(spark, tmp_path):
    """Every day before 2026-09-27 has no election directory at all, and reading a path
    that does not exist fails rather than returning nothing."""
    bronze, items, election = a_clean_day_of_bronze(tmp_path)

    counts = build_silver(spark, bronze, items, election, str(tmp_path / "silver"), day=DAY)

    assert counts["election"] == 0


def test_election_payloads_across_hours_are_all_written_with_the_day_built(spark, tmp_path):
    bronze, items, election = a_day_of_bronze(tmp_path)
    write_election(Path(election) / "hr=11", election_payload(BASE_MS + 3_600_000, DIAZ, COLE))
    output = str(tmp_path / "silver")

    counts = build_silver(spark, bronze, items, election, output, day=DAY)

    rows = _day_of(spark, f"{output}/election", DAY).collect()
    assert counts["election"] == 6
    assert len({row.source_timestamp for row in rows}) == 2


def test_a_malformed_election_object_is_recorded_with_the_bazaar_rejects(spark, tmp_path):
    bronze, items, election = a_day_of_bronze(tmp_path)
    (Path(election) / "hr=10" / "1789726800000.json.gz").write_bytes(
        gzip.compress(b"{truncated", mtime=0)
    )

    counts = build_silver(spark, bronze, items, election, str(tmp_path / "silver"), day=DAY)

    assert counts["rejects"] == 2
    assert counts["election"] == 3
