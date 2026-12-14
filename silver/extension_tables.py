"""Additional Silver outputs, independent of the daily six-table publication."""

from pathlib import Path

from silver.bronze import BAZAAR_COLUMNS, LEVELS


def write_depth(db, files, path: Path, quote_sink=None):
    """Write one UTC hour from immutable, timestamp-named local objects."""
    docs = db.read_json([str(p) for p in files], format="unstructured", filename=True,
                        hive_partitioning=False, columns=BAZAAR_COLUMNS if quote_sink else {"lastUpdated": "BIGINT", "products":
                        f"MAP(VARCHAR, STRUCT(buy_summary {LEVELS}, sell_summary {LEVELS}))"})
    status = ", p.value.quick_status AS quick_status" if quote_sink else ""
    docs.query("docs", f"""
        CREATE TEMP TABLE sampled_books AS
        WITH expanded AS (
            SELECT lastUpdated AS source_ms, filename AS object_key,
                   row_number() OVER (ORDER BY lastUpdated) AS seq,
                   unnest(map_entries(products)) AS p
            FROM docs
        )
        SELECT source_ms, object_key, seq, p.key AS product_id,
               p.value.buy_summary AS asks, p.value.sell_summary AS bids{status}
        FROM expanded
    """)
    try:
        actual = db.execute("""
            SELECT object_key, source_ms, seq FROM sampled_books GROUP BY ALL
        """).fetchall()
        expected = {(str(p), int(p.name.split(".")[0])) for p in files}
        if len(actual) != len(files) or {(key, stamp) for key, stamp, _ in actual} != expected:
            raise ValueError("Unexpected, empty or mistimed snapshot")
        if quote_sink:
            quote_sink(db.table('sampled_books'))
        expected_sides = 2 * db.execute("SELECT count(*) FROM sampled_books").fetchone()[0]
        write_runs(db, path)
        observed = db.execute("""
            SELECT sum(observations) FROM read_parquet(?, hive_partitioning=false)
        """, [str(path)]).fetchone()[0]
        if observed != expected_sides:
            raise ValueError("Depth coverage mismatch")
    finally:
        db.execute("DROP TABLE temp.sampled_books")


def write_runs(db, path: Path):
    # One array per run keeps price ties, original order, nulls and empty lists.
    # The run ends at its last confirmed observation, never at a future observation.
    db.sql("""
        WITH sides AS (
            SELECT product_id, source_ms, seq, 'ask' AS side, asks AS levels FROM sampled_books
            UNION ALL
            SELECT product_id, source_ms, seq, 'bid', bids FROM sampled_books
        ), changes AS (
            SELECT *, CASE WHEN seq = lag(seq) OVER w + 1
                AND source_ms - lag(source_ms) OVER w BETWEEN 1 AND 30000
                AND source_ms // 3600000 = lag(source_ms) OVER w // 3600000
                AND levels IS NOT DISTINCT FROM lag(levels) OVER w
                THEN 0 ELSE 1 END AS changed
            FROM sides WINDOW w AS (PARTITION BY product_id, side ORDER BY source_ms)
        ), runs AS (
            SELECT *, sum(changed) OVER (PARTITION BY product_id, side ORDER BY source_ms) AS run
            FROM changes
        )
        SELECT product_id, side, min(source_ms) AS first_ms, max(source_ms) AS last_ms,
               count(*) AS observations, first(levels) AS levels
        FROM runs GROUP BY product_id, side, run ORDER BY product_id, side, first_ms
    """).write_parquet(str(path), compression="zstd")


def write_catalogue(db, files, path: Path):
    """Version all items. Keep variable ingredient and requirement structures as JSON."""
    if path.exists():
        raise FileExistsError(path)
    docs = db.read_json([str(p) for p in files], format="unstructured", hive_partitioning=False,
                        columns={"lastUpdated": "BIGINT", "items": """STRUCT(
        id VARCHAR, name VARCHAR, material VARCHAR, category VARCHAR, tier VARCHAR,
        npc_sell_price DOUBLE, unstackable BOOLEAN, soulbound VARCHAR, requirements JSON,
        generator VARCHAR, generator_tier INTEGER, components JSON, upgrade_costs JSON,
        recipes JSON, salvages JSON, obtainment VARCHAR)[]"""})
    docs.query("docs", """
        SELECT source_ms, item.id AS item_id, item.* EXCLUDE(id)
        FROM (SELECT lastUpdated AS source_ms, unnest(items) AS item FROM docs)
        ORDER BY source_ms, item.id
    """).write_parquet(str(path), compression="zstd")
