"""The batch job: read a day of bronze, build every silver table, write them."""

import gzip
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from tests.builders import (
    COLE,
    DIAZ,
    bazaar_payload,
    collect,
    election_payload,
    entry,
    write_bronze,
    write_election,
    write_items,
)

from silver.job import TABLES, build_silver, completion_record, connect, plan_run, read_partition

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


def table(con, output_root, name):
    return con.sql(f"SELECT * FROM read_parquet('{output_root}/{name}/**/*.parquet', hive_partitioning = true)")


def contents(con, output_root) -> dict:
    """Every row of every table, ordered, so equality compares content and not just counts."""
    return {name: sorted(str(row) for row in collect(table(con, output_root, name))) for name in TABLES}


def files(output_root) -> dict:
    return {str(path.relative_to(output_root)): path.read_bytes() for path in Path(output_root).rglob("*.parquet")}


def test_running_the_job_twice_reproduces_the_day_exactly(con, tmp_path):
    """The Phase 3 exit criterion, end to end.

    Reprocessing must reproduce a day exactly, not merely produce the same row count. Any
    dependence on the wall clock, on batch composition or on non-deterministic ordering
    shows up here, down to the bytes of each file.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")

    first_counts = build_silver(con, bronze, items, election, output, day=DAY)
    first_contents, first_files = contents(con, output), files(output)

    second_counts = build_silver(con, bronze, items, election, output, day=DAY)

    assert first_counts == second_counts
    assert contents(con, output) == first_contents
    assert files(output) == first_files
    assert set(first_counts) == set(TABLES)
    assert all(count > 0 for count in first_counts.values()), first_counts
    # The malformed object is carried, not dropped, and does not stop the other tables.
    assert first_counts["rejects"] == 1


def test_the_cli_derives_paths_and_the_day_from_the_date():
    # The day comes from the requested date, never the clock, so a rerun of an old day
    # stamps the same batch_date it stamped the first time.
    plan = plan_run(["--date", "2026-09-19", "--lake", "/lake"])

    assert plan.bronze_path == "/lake/bronze/bazaar/dt=2026-09-19"
    assert plan.items_path == "/lake/bronze/items"
    assert plan.election_path == "/lake/bronze/election/dt=2026-09-19"
    assert plan.output_root == "/lake/silver"
    assert plan.day == date(2026, 9, 19)


def test_the_date_defaults_to_yesterday_so_a_daily_trigger_builds_a_complete_day():
    # A scheduled run fires early on day N+1 and must build day N. Defaulting to today
    # would build a day still in progress and then never revisit it.
    plan = plan_run(["--lake", "/lake"], today=date(2026, 9, 20))

    assert plan.bronze_path == "/lake/bronze/bazaar/dt=2026-09-19"
    assert plan.day == date(2026, 9, 19)


def test_the_completion_record_carries_the_counts_and_the_measured_memory():
    # The line the rejects alert matches on, now also the exact memory peak: Cloud Run's own
    # metric samples once a minute and misses a peak shorter than that.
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


def test_the_thread_count_follows_the_deployed_task_size(monkeypatch):
    # The container sees the host's cores, not the vCPUs it was given. Set from the job's
    # environment, the count changes with --cpu at deploy time and never disagrees with it.
    monkeypatch.setenv("DUCKDB_THREADS", "3")

    connection = connect()

    assert connection.execute("SELECT current_setting('threads')").fetchone()[0] == 3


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


def test_counts_describe_the_day_built_not_every_day_in_the_table(con, tmp_path):
    """Row counts are read back from the written partitions, so they must be filtered.

    Reading a partitioned table whole would report the running total of every day ever
    built, and would re-read the entire table to do it. The number belongs to this run.
    """
    output = str(tmp_path / "silver")
    first_bronze, items, first_election = a_day_of_bronze(tmp_path)
    build_silver(con, first_bronze, items, first_election, output, day=date(2026, 9, 18))

    second_bronze, _, second_election = a_second_day_of_bronze(tmp_path)
    counts = build_silver(con, second_bronze, items, second_election, output, day=date(2026, 9, 19))

    every_quote = collect(table(con, output, "quotes"))
    assert counts["quotes"] == len([row for row in every_quote if str(row.dt) == "2026-09-19"])
    assert counts["snapshots"] == 2
    # Both days are still on disk; only the reported numbers are scoped to this run.
    assert len(every_quote) > counts["quotes"]


def test_a_partition_is_read_back_with_its_own_columns_not_an_older_ones(con, tmp_path):
    """Adding a column must not be blocked by partitions written before it existed.

    A reader that unifies one schema across every partition resolves a column added today
    against a file from last week. The partition just written is read directly instead.
    """
    for day, query in (
        ("2026-09-17", "SELECT 1 AS before"),
        ("2026-09-18", "SELECT 1 AS before, 2 AS added"),
    ):
        (tmp_path / "t" / f"dt={day}").mkdir(parents=True)
        con.execute(f"COPY ({query}) TO '{tmp_path}/t/dt={day}/part-0.parquet' (FORMAT parquet)")

    partition = read_partition(con, str(tmp_path / "t"), date(2026, 9, 18))

    assert "added" in partition.columns
    assert [r.added for r in collect(partition)] == [2]


def test_the_build_leaves_only_the_tables_and_publication_record(con, tmp_path):
    """Intermediate work stays in the engine, never in the lake.

    Spark staged a columnar copy of a whole day of bronze, on the order of a gigabyte, next
    to the tables. Left behind, a copy like that roughly doubles what the lake stores.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = tmp_path / "silver"

    build_silver(con, bronze, items, election, str(output), day=DAY)

    assert sorted(path.name for path in output.iterdir()) == sorted((*TABLES, "publications"))


def test_rejects_from_an_earlier_day_survive_a_later_build(con, tmp_path):
    """The table whose purpose is to lose nothing has to retain across days.

    Written whole, every daily run replaced it with that day's rejects, and a day with
    none replaced it with nothing. Every production run so far has been clean, so the
    defect destroyed no data before it was found.
    """
    output = str(tmp_path / "silver")
    first_bronze, items, first_election = a_day_of_bronze(tmp_path)
    build_silver(con, first_bronze, items, first_election, output, day=DAY)

    second_bronze, _, second_election = a_second_day_of_bronze(tmp_path)
    counts = build_silver(con, second_bronze, items, second_election, output, day=date(2026, 9, 19))

    assert counts["rejects"] == 0
    kept = collect(table(con, output, "rejects"))
    assert [(str(row.dt), row.object_key.rsplit("/", 1)[-1]) for row in kept] == [
        ("2026-09-18", "1789740000000.json.gz")
    ]


def test_rebuilding_a_day_that_no_longer_rejects_anything_clears_its_rejects(con, tmp_path):
    """The day built is replaced even when a table has no rows for it.

    Only the days present in the rows were written, so the rebuild left the first build's
    reject in place and reported it again, to the count and to the rejects alert.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")
    build_silver(con, bronze, items, election, output, day=DAY)

    # Stands in for a parser fix that now accepts the object.
    (Path(bronze) / "1789740000000.json.gz").unlink()
    counts = build_silver(con, bronze, items, election, output, day=DAY)

    assert counts["rejects"] == 0
    assert collect(table(con, output, "rejects")) == []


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


def test_a_day_with_no_exceptions_reports_zero_rather_than_failing(con, tmp_path):
    """No rows writes an empty partition for the day, which counts as zero.

    The exceptions count read that day's partition back directly, so a clean day failed
    after every table had already been written, the same trap the rejects count avoids.
    """
    bronze, items, election = a_clean_day_of_bronze(tmp_path)

    counts = build_silver(con, bronze, items, election, str(tmp_path / "silver"), day=DAY)

    assert counts["exceptions"] == 0


def test_an_uncatalogued_product_is_kept_in_the_dimension_not_raised_as_an_exception(con, tmp_path):
    """Half the market is permanently absent from the items catalogue.

    Raising each such product as an exception wrote 1,171 identical rows every day for a
    condition that never changes, while the dimension already records it for every day as
    is_bazaar_native.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")

    build_silver(con, bronze, items, election, output, day=DAY)

    exceptions = collect(read_partition(con, f"{output}/exceptions", DAY))
    assert {(row.product_id, row.exception_type) for row in exceptions} == {
        ("SHARD_KUUDRA", "ZERO_VOLUME")
    }
    dimension = collect(read_partition(con, f"{output}/dim_products", DAY))
    assert {row.product_id: row.is_bazaar_native for row in dimension} == {
        "DIAMOND": False,
        "SHARD_KUUDRA": True,
    }


def test_snapshots_and_exceptions_carry_the_day_built_as_batch_date(con, tmp_path):
    """The day a batch built, stored in the rows as well as in each partition's name.

    It was a midnight timestamp named ingested_at and detected_at, which read as an event
    time: a 23:59 snapshot claimed to be ingested at 00:00 the same day. Exceptions were
    partitioned by it rather than by the day built, so the two could disagree.
    """
    bronze, items, election = a_day_of_bronze(tmp_path)
    output = str(tmp_path / "silver")

    build_silver(con, bronze, items, election, output, day=DAY)

    for name in ("snapshots", "exceptions", "election"):
        rows = collect(read_partition(con, f"{output}/{name}", DAY))
        assert rows and {row.batch_date for row in rows} == {DAY}, name


def test_rebuilding_a_past_day_keeps_products_first_traded_later(con, tmp_path):
    """The dimension was replaced whole from one day's traded products.

    Rebuilding a past day therefore narrowed the whole dimension to the products that
    traded on it, silently dropping every product first seen afterwards from a table the
    gold layer joins against.
    """
    output = str(tmp_path / "silver")
    first_bronze, items, first_election = a_day_of_bronze(tmp_path)
    build_silver(con, first_bronze, items, first_election, output, day=DAY)
    second_bronze, _, second_election = a_second_day_of_bronze(tmp_path)
    build_silver(con, second_bronze, items, second_election, output, day=date(2026, 9, 19))

    build_silver(con, first_bronze, items, first_election, output, day=DAY)

    assert "ENCHANTED_DIAMOND" in {row.product_id for row in collect(table(con, output, "dim_products"))}


def test_a_rebuild_reproduces_the_dimension_the_day_first_produced(con, tmp_path):
    """The catalogue keeps growing, so an unbounded read of it is not replayable.

    read_items took every version ever fetched, so rebuilding a past day attached
    catalogue versions that did not exist on it and produced more rows than the original
    run. The exit criterion is that a rebuilt day is identical, not merely similar.
    """
    output = str(tmp_path / "silver")
    bronze, items, election = a_day_of_bronze(tmp_path)
    build_silver(con, bronze, items, election, output, day=DAY)
    original = sorted(str(row) for row in collect(read_partition(con, f"{output}/dim_products", DAY)))

    # The catalogue gains a version two days after the day being rebuilt.
    write_items(tmp_path / "items", [
        {"id": "DIAMOND", "name": "Diamond", "tier": "UNCOMMON"}
    ], BASE_MS + 2 * 86_400_000)
    build_silver(con, bronze, items, election, output, day=DAY)

    rebuilt = sorted(str(row) for row in collect(read_partition(con, f"{output}/dim_products", DAY)))
    assert rebuilt == original


def test_a_day_before_the_election_was_collected_records_zero(con, tmp_path):
    """Every day before 2026-09-27 has no election directory at all, and reading a path
    that does not exist fails rather than returning nothing."""
    bronze, items, election = a_clean_day_of_bronze(tmp_path)

    counts = build_silver(con, bronze, items, election, str(tmp_path / "silver"), day=DAY)

    assert counts["election"] == 0


def test_election_payloads_across_hours_are_all_written_with_the_day_built(con, tmp_path):
    bronze, items, election = a_day_of_bronze(tmp_path)
    write_election(Path(election) / "hr=11", election_payload(BASE_MS + 3_600_000, DIAZ, COLE))
    output = str(tmp_path / "silver")

    counts = build_silver(con, bronze, items, election, output, day=DAY)

    rows = collect(read_partition(con, f"{output}/election", DAY))
    assert counts["election"] == 6
    assert len({row.source_timestamp for row in rows}) == 2


def test_a_malformed_election_object_is_recorded_with_the_bazaar_rejects(con, tmp_path):
    bronze, items, election = a_day_of_bronze(tmp_path)
    (Path(election) / "hr=10" / "1789726800000.json.gz").write_bytes(
        gzip.compress(b"{truncated", mtime=0)
    )

    counts = build_silver(con, bronze, items, election, str(tmp_path / "silver"), day=DAY)

    assert counts["rejects"] == 2
    assert counts["election"] == 3


def publication(output):
    return json.loads((output / "publications" / f"{DAY}.json").read_text())


def test_complete_publication_matches_every_written_count(con, tmp_path):
    output = tmp_path / "silver"
    counts = build_silver(con, *a_day_of_bronze(tmp_path), str(output), DAY)
    marker = publication(output)
    assert marker["status"] == "complete"
    assert marker["dt"] == DAY.isoformat()
    assert {name: marker[name] for name in TABLES} == counts


@pytest.mark.parametrize("source", ["bazaar", "election"])
def test_misdated_input_cannot_publish_either_day(con, tmp_path, source):
    output = tmp_path / "silver"
    bronze, items, election = a_day_of_bronze(tmp_path)
    tomorrow = BASE_MS + 86_400_000
    if source == "bazaar":
        write_bronze(Path(bronze), bazaar_payload(tomorrow, DIAMOND=([entry(123.)], [])))
    else:
        write_election(Path(election), election_payload(tomorrow, DIAZ, COLE))
    with pytest.raises(ValueError, match="outside"):
        build_silver(con, bronze, items, election, str(output), DAY)
    assert not files(output)
    assert not list(output.rglob("*.json"))


def test_late_transform_failure_preserves_the_last_complete_day(con, tmp_path, monkeypatch):
    output = tmp_path / "silver"
    inputs = a_day_of_bronze(tmp_path)
    build_silver(con, *inputs, str(output), DAY)
    before = files(output)
    write_bronze(Path(inputs[0]), bazaar_payload(BASE_MS + 60000, DIAMOND=([entry(99.)], [])))

    def fail(*args, **kwargs):
        raise RuntimeError("catalogue failed")

    monkeypatch.setattr("silver.job.read_items", fail)
    with pytest.raises(RuntimeError, match="catalogue"):
        build_silver(con, *inputs, str(output), DAY)
    assert files(output) == before
    assert publication(output)["status"] == "complete"


def test_interrupted_publication_is_visible_and_can_be_retried(con, tmp_path, monkeypatch):
    output = tmp_path / "silver"
    inputs = a_day_of_bronze(tmp_path)
    build_silver(con, *inputs, str(output), DAY)
    target = output / "snapshots" / f"dt={DAY}" / "part-0.parquet"
    previous = target.read_bytes()
    replace = Path.replace

    def interrupt(path, dest):
        if dest == target:
            raise OSError("interrupted")
        return replace(path, dest)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            build_silver(con, *inputs, str(output), DAY)
    assert target.read_bytes() == previous
    assert publication(output)["status"] == "publishing"
    build_silver(con, *inputs, str(output), DAY)
    assert publication(output)["status"] == "complete"


def test_pretty_printed_objects_and_malformed_objects_in_one_build(con, tmp_path):
    inputs = a_day_of_bronze(tmp_path)
    for directory in inputs:
        path = next(p for p in Path(directory).rglob("*.json.gz") if gzip.decompress(p.read_bytes()) != b"{truncated")
        payload = json.loads(gzip.decompress(path.read_bytes()))
        path.write_bytes(gzip.compress(json.dumps(payload, indent=2).encode()))
    counts = build_silver(con, *inputs, str(tmp_path / "silver"), DAY)
    assert counts["quotes"] == 6
    assert counts["election"] == 3
    assert counts["rejects"] == 1
    assert counts["dim_products"] == 2


def test_truncated_gzip_cannot_replace_a_complete_day(con, tmp_path):
    output = tmp_path / "silver"
    inputs = a_clean_day_of_bronze(tmp_path)
    build_silver(con, *inputs, str(output), DAY)
    before = files(output)
    (Path(inputs[0]) / "corrupt.json.gz").write_bytes(gzip.compress(b'{"success":true}')[:15])
    with pytest.raises((EOFError, OSError)):
        build_silver(con, *inputs, str(output), DAY)
    assert files(output) == before
    assert publication(output)["status"] == "complete"
