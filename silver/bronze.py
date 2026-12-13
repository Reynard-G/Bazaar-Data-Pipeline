"""Staging raw bronze objects into the quote grain the silver tables are built from."""

from __future__ import annotations

import gzip
import json
from typing import Callable, NamedTuple

from duckdb import DuckDBPyConnection, DuckDBPyRelation, InvalidInputException

from silver.quotes import encode_quotes
from silver.timestamps import from_epoch_ms

LEVELS = "STRUCT(amount BIGINT, pricePerUnit DOUBLE, orders INTEGER)[]"
# Only the volume half: quick_status's prices are top-2% weighted averages that nothing
# downstream may treat as a price, so they are never read.
QUICK_STATUS = (
    "STRUCT(buyVolume BIGINT, buyMovingWeek BIGINT, buyOrders INTEGER, "
    "sellVolume BIGINT, sellMovingWeek BIGINT, sellOrders INTEGER)"
)
# Declared, never inferred. products is a map of ~2,200 keys, so inference would yield one
# column per product and reshape the read whenever Hypixel lists a new item.
BAZAAR_COLUMNS = {
    "lastUpdated": "BIGINT",
    "products": (
        f"MAP(VARCHAR, STRUCT(buy_summary {LEVELS}, sell_summary {LEVELS}, quick_status {QUICK_STATUS}))"
    ),
}
# A bazaar object is one JSON document of about 3.6 MB including any formatting.
MAXIMUM_OBJECT_BYTES = 64 * 2**20


class BronzeRead(NamedTuple):
    """The three grains of a read. Nothing is dropped: an unusable object lands in rejects."""

    quotes: DuckDBPyRelation
    documents: DuckDBPyRelation
    rejects: DuckDBPyRelation


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def list_objects(con: DuckDBPyConnection, path: str) -> list[str]:
    """Every object under path, including its hour directories, or none if path is absent."""
    pattern = f"{path.rstrip('/')}/**/*.json.gz"
    return [row[0] for row in con.execute("SELECT file FROM glob(?) ORDER BY file", [pattern]).fetchall()]


def read_json(con: DuckDBPyConnection, files: list[str], columns: dict[str, str]) -> DuckDBPyRelation:
    """A complete document can span lines. Read only the declared fields."""
    file_list = ", ".join(_text(path) for path in files)
    column_types = ", ".join(f"{_text(name)}: {_text(kind)}" for name, kind in columns.items())
    return con.sql(f"""
        SELECT filename AS object_key, * EXCLUDE (filename)
        FROM read_json(
          [{file_list}],
          format = 'unstructured',
          columns = {{{column_types}}},
          filename = true,
          -- Keep valid book fields when a status field has an unexpected type.
          -- Structural JSON errors still raise for unstructured documents.
          ignore_errors = true,
          maximum_object_size = {MAXIMUM_OBJECT_BYTES}
        )
    """)


def _raw_if_unparseable(object_key: str) -> str | None:
    """What a reject keeps of its object: the whole text when it is not JSON at all."""
    with gzip.open(object_key, "rt", encoding="utf-8") as handle:
        text = handle.read()
    try:
        json.loads(text)
    except ValueError:
        return text
    return None


def stage_documents(
    con: DuckDBPyConnection,
    name: str,
    files: list[str],
    columns: dict[str, str],
    project: Callable[[DuckDBPyRelation], DuckDBPyRelation],
) -> DuckDBPyRelation:
    """Keep the narrow projection in DuckDB. Split a failed scan to isolate bad JSON.

    Each INSERT is a separate statement, so a failed scan contributes no partial rows.
    Skip malformed JSON only. Propagate exceptions on valid documents. Callers find
    rejects from the difference in object keys.
    """
    def rows(batch: list[str]) -> DuckDBPyRelation:
        return project(read_json(con, batch, columns))

    # Bind the declared schema without reading a document, including all-reject days.
    con.execute(f"DROP TABLE IF EXISTS {name}")
    rows(files[:1]).limit(0).create(name)

    def insert(batch: list[str]) -> None:
        try:
            rows(batch).insert_into(name)
        except InvalidInputException:
            if len(batch) == 1:
                if _raw_if_unparseable(batch[0]) is None:
                    raise
                return
            middle = len(batch) // 2
            insert(batch[:middle])
            insert(batch[middle:])

    insert(files)
    return con.table(name)


def rejects_table(con: DuckDBPyConnection, name: str, object_keys: list[str]) -> DuckDBPyRelation:
    con.execute(f"CREATE OR REPLACE TEMP TABLE {name} (object_key VARCHAR, raw VARCHAR)")
    if object_keys:
        con.executemany(
            f"INSERT INTO {name} VALUES (?, ?)", [(key, _raw_if_unparseable(key)) for key in object_keys]
        )
    return con.table(name)


def stage_bronze(con: DuckDBPyConnection, path: str) -> BronzeRead:
    """Read clean batches once, keeping only what the quotes need.

    A day of books held in memory is several gigabytes, while everything silver keeps from
    them is read off the top of each side. The quotes are therefore taken in the same pass
    as the parse, and only they are kept, with the object each came from.

    An object is usable when it carries a snapshot time and at least one product; any other
    object is a reject, found as an object no quote came from.
    """
    files = list_objects(con, path)
    if not files:
        raise FileNotFoundError(f"no bronze objects under {path}")

    def quotes_from(objects: DuckDBPyRelation) -> DuckDBPyRelation:
        books = objects.query("objects", f"""
            SELECT
              object_key,
              {from_epoch_ms("lastUpdated")} AS source_timestamp,
              entry.key AS product_id,
              -- Hypixel names each summary for the taker's action: buy_summary holds the sell
              -- offers an instant buy fills from, sell_summary the buy orders an instant sell
              -- fills. Renamed here, once, so nothing downstream reads the inverted names.
              entry.value.buy_summary AS sell_offers,
              entry.value.sell_summary AS buy_orders,
              entry.value.quick_status AS quick_status
            FROM (SELECT object_key, lastUpdated, unnest(map_entries(products)) AS entry FROM objects)
        """)
        return encode_quotes(books).filter("source_timestamp IS NOT NULL")

    staged = stage_documents(con, "staged_quotes", files, BAZAAR_COLUMNS, quotes_from)
    usable = {key for (key,) in staged.project("object_key").distinct().fetchall()}
    quotes = staged.project("* EXCLUDE (object_key)")
    return BronzeRead(
        quotes=quotes,
        documents=quotes.aggregate("source_timestamp, count(*) AS product_count", "source_timestamp"),
        rejects=rejects_table(con, "bronze_rejects", [key for key in files if key not in usable]),
    )
