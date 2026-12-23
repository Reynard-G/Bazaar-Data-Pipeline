"""Partitioned Parquet output for the silver tables."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import uuid4

from duckdb import DuckDBPyRelation

from silver.timestamps import utc_day

PARTITION_FILE = "part-0.parquet"


def publish_file(incoming: Path, directory: Path) -> None:
    """Install the new file before removing any legacy multi-part output."""
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / PARTITION_FILE
    incoming.replace(target)
    for existing in directory.glob("*.parquet"):
        if existing != target:
            existing.unlink()


def write_partitioned(relation: DuckDBPyRelation, path: str, order_by: str, day: date) -> None:
    """Replace the partition of the day built, and of any other day in relation, with one file.

    The day built is written even with no rows, or a rebuild that produces none would leave the
    earlier build's rows. A second file in a partition would double-count its rows. order_by must
    be a total order, so that every rebuild writes the same file.
    """
    present = {partition for (partition,) in relation.project("dt").distinct().fetchall()}
    for partition in sorted(present | {day.isoformat()}):
        directory = Path(path) / f"dt={partition}"
        directory.mkdir(parents=True, exist_ok=True)
        incoming = directory / f".{uuid4().hex}.incoming"
        try:
            relation.filter(f"dt = '{partition}'").project("* EXCLUDE (dt)").order(order_by).write_parquet(
                str(incoming), compression="zstd"
            )
            publish_file(incoming, directory)
        finally:
            incoming.unlink(missing_ok=True)


def write_quotes(quotes: DuckDBPyRelation, path: str, day: date) -> None:
    """Daily partitions by UTC day. One narrow row per product per snapshot, so an hourly
    grain would split a day into slices too small to be worth their own metadata."""
    write_partitioned(
        quotes.project(f"*, {utc_day('source_timestamp')} AS dt"), path, "product_id, source_timestamp", day
    )
