"""The bronze-to-silver batch: read raw objects, build every table, write them.

Everything that could vary between runs is passed in rather than read from the clock, so
reprocessing a day reproduces it exactly instead of merely producing the same row count.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

import duckdb
from duckdb import DuckDBPyConnection, DuckDBPyRelation

from silver.bronze import stage_bronze
from silver.checks import check_level_order, check_quotes
from silver.election import read_election
from silver.memory import MemoryProbe
from silver.products import build_product_dimension, read_items
from silver.snapshots import encode_snapshots
from silver.timestamps import date_literal, utc_day
from silver.write import PARTITION_FILE, publish_file, write_partitioned, write_quotes

TABLES = ("quotes", "snapshots", "dim_products", "exceptions", "rejects", "election")

# Each engine setting the job's environment can size, with the variable that sets it.
ENGINE_SETTINGS = (
    ("DUCKDB_THREADS", "threads"),
    ("DUCKDB_MEMORY_LIMIT", "memory_limit"),
    ("DUCKDB_TEMP_DIRECTORY", "temp_directory"),
)


def build_silver(
    con: DuckDBPyConnection,
    bronze_path: str,
    items_path: str,
    election_path: str,
    output_root: str,
    day: date,
) -> dict[str, int]:
    """Prepare the whole day privately. Only one writer may publish a given day."""
    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root, prefix=f".build-{day}-") as staging:
        counts = _prepare(con, bronze_path, items_path, election_path, staging, day)
        if not counts["snapshots"]:
            raise ValueError(f"No usable snapshots for {day}")

        # BigLake reads six independent paths. Flag interrupted publication until a
        # successful rerun, including on a day that already had a complete build.
        marker = root / "publications" / f"{day}.json"
        marker.parent.mkdir(exist_ok=True)

        def mark(status: str) -> None:
            incoming = Path(staging) / "publication.json"
            incoming.write_text(json.dumps({"dt": day.isoformat(), "status": status, **counts}) + "\n")
            incoming.replace(marker)

        mark("publishing")
        for table in TABLES:
            partition = Path(table) / f"dt={day}"
            publish_file(Path(staging) / partition / PARTITION_FILE, root / partition)
        published = {table: _count_day(con, str(root / table), day) for table in TABLES}
        if published != counts:
            raise RuntimeError(f"Silver {day} readback mismatch: expected {counts}, found {published}")
        mark("complete")
        return published


def _require_day(relation: DuckDBPyRelation, source: str, day: date) -> None:
    if relation.filter(f"{utc_day('source_timestamp')} IS DISTINCT FROM '{day}'").limit(1).fetchone():
        raise ValueError(f"{source} timestamp outside {day} UTC")


def _prepare(
    con: DuckDBPyConnection,
    bronze_path: str,
    items_path: str,
    election_path: str,
    output_root: str,
    day: date,
) -> dict[str, int]:
    """Build every silver table and return the row count written to each.

    Bronze is parsed once, into the quote grain, and the other bronze tables derive from
    that. Quotes are then read back from the written partition for the checks, the product
    dimension and the counts, so everything downstream runs against the output itself.
    """
    bronze = stage_bronze(con, bronze_path)
    return write_core(con, bronze, items_path, election_path, output_root, day, TABLES)


def write_core(con, bronze, items_path, election_path, output_root, day, tables):
    """Write selected core files privately. Only build_silver publishes to live paths."""
    if bronze is not None:
        _require_day(bronze.documents, "bazaar", day)
    if "snapshots" in tables:
        write_partitioned(
            _by_utc_day(encode_snapshots(bronze.documents, day)), f"{output_root}/snapshots", "source_timestamp", day
        )
    if "election" in tables or "rejects" in tables:
        election = read_election(con, election_path)
        _require_day(election.perks, "election", day)
        if "election" in tables:
            write_partitioned(
                _by_utc_day(election.perks.project(f"*, {date_literal(day)} AS batch_date")),
                f"{output_root}/election", "source_timestamp, role, perk_name NULLS FIRST", day,
            )
        if "rejects" in tables:
            write_partitioned(
                _for_day(bronze.rejects.union(election.rejects), day), f"{output_root}/rejects", "object_key", day
            )

    if "quotes" in tables:
        write_quotes(bronze.quotes, f"{output_root}/quotes", day)
    if "exceptions" in tables or "dim_products" in tables:
        quotes = read_partition(con, f"{output_root}/quotes", day) if "quotes" in tables else bronze.quotes
        if "exceptions" in tables:
            write_partitioned(
                _for_day(check_quotes(quotes, day).union(check_level_order(quotes, day)), day),
                f"{output_root}/exceptions", "product_id, exception_type, details_json", day,
            )
        if "dim_products" in tables:
            dimension = build_product_dimension(
                quotes.project("product_id").distinct(), read_items(con, items_path, through=day), day
            )
            write_partitioned(_for_day(dimension, day), f"{output_root}/dim_products", "product_id, valid_from", day)

    return {table: _count_day(con, f"{output_root}/{table}", day) for table in tables}


def read_partition(con: DuckDBPyConnection, path: str, day: date) -> DuckDBPyRelation:
    """One day's partition of a written table, read directly.

    Read through the table root, one schema is unified across every partition, so a column
    added today would be resolved against files written before it existed. It is also
    cheaper: no listing of days this run does not touch.
    """
    return con.sql(f"SELECT * FROM read_parquet('{path}/dt={day.isoformat()}/*.parquet')")


def _count_day(con: DuckDBPyConnection, path: str, day: date) -> int:
    return read_partition(con, path, day).aggregate("count(*)").fetchone()[0]


def _by_utc_day(relation: DuckDBPyRelation) -> DuckDBPyRelation:
    return relation.project(f"*, {utc_day('source_timestamp')} AS dt")


def _for_day(relation: DuckDBPyRelation, day: date) -> DuckDBPyRelation:
    """Partition a table that carries no timestamp of its own by the day that built it."""
    return relation.project(f"*, '{day.isoformat()}' AS dt")


def connect() -> DuckDBPyConnection:
    """A session sized by the job's environment.

    The task's vCPUs and memory are chosen at deploy time, so the engine is sized by
    variables set beside --cpu and --memory rather than by what it detects in the
    container, and the two cannot disagree (as SPARK_DRIVER_MEMORY was, ADR-019).
    """
    config = {setting: os.environ[variable] for variable, setting in ENGINE_SETTINGS if os.environ.get(variable)}
    return duckdb.connect(config=config)


class RunPlan(NamedTuple):
    bronze_path: str
    items_path: str
    election_path: str
    output_root: str
    day: date


def plan_run(argv: list[str] | None = None, today: date | None = None) -> RunPlan:
    """Resolve one day's paths and the day itself.

    The day comes from the requested date rather than the clock, and everything the batch
    stamps on its rows derives from it, so a rerun of an old day stamps what it stamped the
    first time. Without that, every reprocess would differ and the exit criterion would be
    unmeetable.
    """
    parser = argparse.ArgumentParser(prog="silver", description="Build silver from bronze for one day.")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help="UTC day to build, YYYY-MM-DD. Defaults to yesterday, the most recent complete day.",
    )
    parser.add_argument("--lake", required=True, help="Lake root as a local path, e.g. the bucket's mount")
    arguments = parser.parse_args(argv)

    # A scheduled run fires early on day N+1 and must build day N. Defaulting to today would
    # build a day still in progress and then never revisit it.
    day = arguments.date or (today or datetime.now(timezone.utc).date()) - timedelta(days=1)
    lake = arguments.lake.rstrip("/")
    return RunPlan(
        bronze_path=f"{lake}/bronze/bazaar/dt={day.isoformat()}",
        items_path=f"{lake}/bronze/items",
        election_path=f"{lake}/bronze/election/dt={day.isoformat()}",
        output_root=f"{lake}/silver",
        day=day,
    )


def completion_record(day: date, elapsed_seconds: float, counts: dict[str, int], memory: dict) -> dict:
    return {
        "severity": "INFO",
        "message": "silver build complete",
        "date": day.isoformat(),
        "elapsed_seconds": round(elapsed_seconds, 1),
        **counts,
        **memory,
    }


def main(argv: list[str] | None = None) -> int:
    plan = plan_run(argv)
    probe = MemoryProbe()
    probe.start()
    con = connect()
    started = time.monotonic()
    try:
        counts = build_silver(
            con, plan.bronze_path, plan.items_path, plan.election_path, plan.output_root, plan.day
        )
    finally:
        con.close()

    print(json.dumps(completion_record(plan.day, time.monotonic() - started, counts, probe.stop())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
