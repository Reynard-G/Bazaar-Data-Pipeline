"""The mayor and minister perks in force, one row per perk, from the election resource."""

from __future__ import annotations

from typing import NamedTuple

from duckdb import DuckDBPyConnection, DuckDBPyRelation

from silver.bronze import list_objects, rejects_table, stage_documents
from silver.timestamps import from_epoch_ms

# Declared, never inferred. The resource also lists the running election with every
# candidate's perks, which silver does not keep, so it is not declared at all.
ELECTION_COLUMNS = {
    "lastUpdated": "BIGINT",
    "mayor": (
        "STRUCT(key VARCHAR, name VARCHAR, perks STRUCT(name VARCHAR)[], "
        "minister STRUCT(key VARCHAR, name VARCHAR, perk STRUCT(name VARCHAR)), "
        "election STRUCT(year INTEGER))"
    ),
}
NO_PERKS = """
    SELECT NULL::TIMESTAMPTZ AS source_timestamp, NULL::INTEGER AS election_year,
      NULL::VARCHAR AS role, NULL::VARCHAR AS candidate_key, NULL::VARCHAR AS candidate_name,
      NULL::VARCHAR AS perk_name
    WHERE false
"""


class ElectionRead(NamedTuple):
    perks: DuckDBPyRelation
    rejects: DuckDBPyRelation


def read_election(con: DuckDBPyConnection, path: str) -> ElectionRead:
    """One row per perk in force, and one reject per object that is not a usable payload.

    A mayor holding no perks, such as Mayor Nancy standing in when nobody is elected, keeps
    one row with a null perk: dropping the payload would lose the record that no perk
    applied. A special mayor has no minister, so that payload yields mayor rows only. A
    payload without a mayor is a reject; the collector quarantines those, so one reaching
    bronze means that check changed.

    Every day before 2026-09-27 has no election directory, and reads as empty.
    """
    files = list_objects(con, path)
    if not files:
        return ElectionRead(con.sql(NO_PERKS), rejects_table(con, "election_rejects", []))

    def with_mayor(objects: DuckDBPyRelation) -> DuckDBPyRelation:
        return objects.query("objects", f"""
            SELECT object_key, {from_epoch_ms("lastUpdated")} AS source_timestamp, mayor
            FROM objects
            WHERE lastUpdated IS NOT NULL AND mayor IS NOT NULL
        """)

    payloads = stage_documents(con, "election_payloads", files, ELECTION_COLUMNS, with_mayor)
    perks = payloads.query("payloads", """
        SELECT
          source_timestamp,
          mayor.election.year AS election_year,
          'MAYOR' AS role,
          mayor.key AS candidate_key,
          mayor.name AS candidate_name,
          unnest(
            CASE WHEN len(mayor.perks) > 0
              THEN list_transform(mayor.perks, lambda perk: perk.name)
              ELSE [NULL::VARCHAR]
            END
          ) AS perk_name
        FROM payloads
        UNION ALL
        SELECT
          source_timestamp,
          mayor.election.year,
          'MINISTER',
          mayor.minister.key,
          mayor.minister.name,
          mayor.minister.perk.name
        FROM payloads
        WHERE mayor.minister IS NOT NULL
    """)
    usable = {key for (key,) in payloads.project("object_key").fetchall()}
    return ElectionRead(perks, rejects_table(con, "election_rejects", [key for key in files if key not in usable]))
