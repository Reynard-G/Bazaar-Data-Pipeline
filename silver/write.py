"""Partitioned Parquet output for the silver tables."""

from __future__ import annotations

from pathlib import Path

from duckdb import DuckDBPyRelation

from silver.timestamps import utc_day

PARTITION_FILE = "part-0.parquet"
# Hidden from readers while it is written: they match *.parquet.
INCOMING_FILE = ".part-0.parquet.incoming"


def write_partitioned(relation: DuckDBPyRelation, path: str, order_by: str) -> None:
    """Replace each day partition present in relation with one file, leaving the rest.

    Only the partitions present are touched, so correcting one day never destroys the rest
    of the table. A partition is always exactly one file: any file an earlier writer left
    beside it, such as Spark's several part files, would double-count its rows.

    order_by must be a total order. The file is then the same on every rebuild of the day,
    not merely its rows.
    """
    days = [day for (day,) in relation.project("dt").distinct().order("dt").fetchall()]
    for day in days:
        directory = Path(path) / f"dt={day}"
        directory.mkdir(parents=True, exist_ok=True)
        incoming = directory / INCOMING_FILE
        relation.filter(f"dt = '{day}'").project("* EXCLUDE (dt)").order(order_by).write_parquet(
            str(incoming), compression="zstd"
        )
        for existing in directory.glob("*.parquet"):
            existing.unlink()
        incoming.rename(directory / PARTITION_FILE)


def write_quotes(quotes: DuckDBPyRelation, path: str) -> None:
    """Daily partitions by UTC day. One narrow row per product per snapshot, so an hourly
    grain would split a day into slices too small to be worth their own metadata."""
    write_partitioned(
        quotes.project(f"*, {utc_day('source_timestamp')} AS dt"), path, "product_id, source_timestamp"
    )
