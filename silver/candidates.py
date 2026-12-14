"""Separate election feeds: ballots and published results."""

import json
from pathlib import Path

from duckdb import DuckDBPyConnection

SCHEMA = """STRUCT(
    source_ms BIGINT, first_seen_ms BIGINT, stage VARCHAR, election_year INTEGER,
    candidate_key VARCHAR, candidate_name VARCHAR, votes BIGINT, perk_count INTEGER,
    perks STRUCT(name VARCHAR, description VARCHAR, minister BOOLEAN)[]
)[]"""


def candidate_rows(doc: dict, *, first_seen_ms: int | None = None, results: bool = False) -> list[dict]:
    """Read only the requested feed. First observation comes from the collector log.

    lastUpdated alone cannot prove when the pipeline knew a ballot. Do not
    use rows without an observed time in an as-of backtest.
    """
    ballot = (doc.get("mayor") or {}).get("election") if results else doc.get("current")
    if not ballot:
        return []
    seen = set()
    rows = []
    for candidate in ballot["candidates"]:
        key = candidate["key"]
        if key in seen:
            raise ValueError(f"Duplicate candidate {key}")
        seen.add(key)
        perks = candidate.get("perks")
        rows.append(dict(
            source_ms=doc["lastUpdated"], first_seen_ms=first_seen_ms,
            stage="result" if results else "ballot", election_year=ballot["year"],
            candidate_key=key, candidate_name=candidate["name"], votes=candidate.get("votes"),
            perk_count=None if perks is None else len(perks),
            perks=None if perks is None else [
                dict(name=p["name"], description=p.get("description"), minister=p.get("minister"))
                for p in perks
            ],
        ))
    return rows


def write_candidates(con: DuckDBPyConnection, rows: list[dict], path: Path) -> None:
    """Write a new local Zstd Parquet file, retaining the schema even for an empty day."""
    if path.exists():
        raise FileExistsError(path)
    if len({r["stage"] for r in rows}) > 1:
        raise ValueError("Keep ballots and results in separate files")
    con.sql(f"""
        SELECT candidate.* FROM (SELECT unnest(CAST(?::JSON AS {SCHEMA})) AS candidate)
        ORDER BY candidate.source_ms, candidate.election_year, candidate.candidate_key
    """, params=[json.dumps(rows)]).write_parquet(str(path), compression="zstd")
