"""Quality checks over the silver tables, returned as exception rows and never raised.

The source can emit odd books, so halting would turn a data quirk into an outage. Zero volume
and out-of-order books are reported once per key per batch: one row per snapshot came to
31,367 for a real half hour, around 1.5M a day.
"""

from __future__ import annotations

from datetime import date

from duckdb import DuckDBPyRelation

from silver.timestamps import date_literal

LEVEL_ORDER = "LEVEL_ORDER"
CROSSED_BOOK = "CROSSED_BOOK"
ZERO_VOLUME = "ZERO_VOLUME"


def _iso_utc(instant: str) -> str:
    """An instant as text in UTC to the millisecond, as Spark's to_json wrote it."""
    return f"strftime({instant} AT TIME ZONE 'UTC', '%Y-%m-%dT%H:%M:%S.%gZ')"


def check_level_order(quotes: DuckDBPyRelation, batch_date: date) -> DuckDBPyRelation:
    """Books whose levels stop running the right way, summarised per product and side.

    encode_quotes decides this per row while the book is still an array, so this reads two
    integer columns.
    """
    return quotes.query("quotes", f"""
        WITH unordered AS (
          SELECT product_id, source_timestamp, 'SELL' AS side, sell_levels_unordered_at AS depth_level
          FROM quotes
          WHERE sell_levels_unordered_at IS NOT NULL
          UNION ALL
          SELECT product_id, source_timestamp, 'BUY', buy_levels_unordered_at
          FROM quotes
          WHERE buy_levels_unordered_at IS NOT NULL
        )
        SELECT
          product_id,
          {date_literal(batch_date)} AS batch_date,
          '{LEVEL_ORDER}' AS exception_type,
          json_object(
            'side', side,
            'depth_level', depth_level,
            'snapshots_unordered', count(*),
            'first_seen', {_iso_utc("min(source_timestamp)")},
            'last_seen', {_iso_utc("max(source_timestamp)")}
          )::VARCHAR AS details_json
        FROM unordered
        GROUP BY product_id, side, depth_level
    """)


def check_quotes(quotes: DuckDBPyRelation, batch_date: date) -> DuckDBPyRelation:
    """Quote-level anomalies: a crossed book, and a product with no orders at all.

    Zero volume means both sides empty, not one. A single empty side is ordinary for a thin
    product, and flagging those would bury the genuinely untraded products in noise.
    """
    return quotes.query("quotes", f"""
        SELECT
          product_id,
          {date_literal(batch_date)} AS batch_date,
          '{CROSSED_BOOK}' AS exception_type,
          json_object(
            'source_timestamp', {_iso_utc("source_timestamp")},
            'best_sell_price', best_sell_price,
            'best_buy_price', best_buy_price
          )::VARCHAR AS details_json
        FROM quotes
        WHERE is_crossed
        UNION ALL
        SELECT
          product_id,
          {date_literal(batch_date)},
          '{ZERO_VOLUME}',
          json_object(
            'snapshots_untraded', count(*),
            'first_seen', {_iso_utc("min(source_timestamp)")},
            'last_seen', {_iso_utc("max(source_timestamp)")}
          )::VARCHAR
        FROM quotes
        WHERE best_sell_price IS NULL AND best_buy_price IS NULL
        GROUP BY product_id
    """)
