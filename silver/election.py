"""The mayor and minister perks in force, one row per perk, from the election resource."""

from __future__ import annotations

from typing import NamedTuple

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from silver.bronze import CORRUPT_COLUMN

# Declared, never inferred. The resource also lists the running election with every
# candidate's perks, which silver does not keep, so it is not declared at all.
ELECTION_SCHEMA = (
    "success boolean, lastUpdated bigint, "
    "mayor struct<key:string, name:string, perks:array<struct<name:string>>, "
    "minister:struct<key:string, name:string, perk:struct<name:string>>, "
    "election:struct<year:int>>, "
    f"{CORRUPT_COLUMN} string"
)
PERKS_SCHEMA = (
    "source_timestamp timestamp, election_year int, role string, "
    "candidate_key string, candidate_name string, perk_name string"
)
REJECTS_SCHEMA = "object_key string, raw string"


class ElectionRead(NamedTuple):
    perks: DataFrame
    rejects: DataFrame


def read_election(spark: SparkSession, path: str) -> ElectionRead:
    """One row per perk in force, and one reject per object that is not a usable payload.

    explode_outer keeps a mayor holding no perks, such as Mayor Nancy standing in when
    nobody is elected, as one row with a null perk: a plain explode would drop the payload
    and with it the record that no perk applied. A special mayor has no minister, so that
    payload yields mayor rows only. A payload without a mayor is a reject; the collector
    quarantines those, so one reaching bronze means that check changed.
    """
    documents = (
        spark.read.schema(ELECTION_SCHEMA)
        .option("multiLine", "true")
        .option("columnNameOfCorruptRecord", CORRUPT_COLUMN)
        .json(path)
        .withColumn("object_key", F.input_file_name())
        .withColumn("source_timestamp", F.timestamp_millis("lastUpdated"))
    )
    usable = F.col("source_timestamp").isNotNull() & F.col("mayor").isNotNull()
    payloads = documents.filter(usable)

    mayor = payloads.select(
        "source_timestamp",
        F.col("mayor.election.year").alias("election_year"),
        F.lit("MAYOR").alias("role"),
        F.col("mayor.key").alias("candidate_key"),
        F.col("mayor.name").alias("candidate_name"),
        F.explode_outer("mayor.perks.name").alias("perk_name"),
    )
    minister = payloads.filter(F.col("mayor.minister").isNotNull()).select(
        "source_timestamp",
        F.col("mayor.election.year").alias("election_year"),
        F.lit("MINISTER").alias("role"),
        F.col("mayor.minister.key").alias("candidate_key"),
        F.col("mayor.minister.name").alias("candidate_name"),
        F.col("mayor.minister.perk.name").alias("perk_name"),
    )
    rejects = documents.filter(~usable).select(
        "object_key", F.col(CORRUPT_COLUMN).alias("raw")
    )
    return ElectionRead(mayor.unionByName(minister), rejects)


def empty_election(spark: SparkSession) -> ElectionRead:
    """What a day before the election was collected reads as."""
    return ElectionRead(
        spark.createDataFrame([], PERKS_SCHEMA), spark.createDataFrame([], REJECTS_SCHEMA)
    )
