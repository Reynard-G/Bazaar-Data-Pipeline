"""The election resource: the mayor and minister perks in force, one row per perk."""

import gzip
from datetime import datetime

import pytest

from tests.builders import COLE, DIAZ, election_payload, write_election

from silver.election import read_election

MOMENT = datetime(2026, 9, 28, 20, 8, 10)
MOMENT_MS = 1790626090000


@pytest.fixture
def day(tmp_path):
    """A day's election directory; payloads go into its hour directories."""
    return tmp_path / "election"


def write_malformed(hour_directory, name: str = "1790629690394.json.gz") -> None:
    hour_directory.mkdir(parents=True, exist_ok=True)
    (hour_directory / name).write_bytes(gzip.compress(b"{truncated", mtime=0))


def test_each_mayor_perk_and_the_minister_perk_is_a_row(spark, day):
    write_election(day / "hr=20", election_payload(MOMENT_MS, DIAZ, COLE))

    read = read_election(spark, str(day))
    rows = read.perks.collect()

    assert sorted((r.role, r.candidate_name, r.perk_name) for r in rows) == [
        ("MAYOR", "Diaz", "Long Term Investment"),
        ("MAYOR", "Diaz", "Volume Trading"),
        ("MINISTER", "Cole", "Mining Fiesta"),
    ]
    assert {(r.source_timestamp, r.election_year) for r in rows} == {(MOMENT, 515)}
    assert {r.role: r.candidate_key for r in rows} == {"MAYOR": "economist", "MINISTER": "mining"}
    assert read.rejects.count() == 0


def test_a_special_mayor_has_no_minister_row(spark, day):
    derpy = ("derpy", "Derpy", ["QUAD TAXES!!!", "TURBO MINIONS!!!", "DOUBLE MOBS HP!!!", "MOAR SKILLZ!!!"])
    write_election(day / "hr=20", election_payload(MOMENT_MS, derpy, None, year=536))

    rows = read_election(spark, str(day)).perks.collect()

    assert {r.role for r in rows} == {"MAYOR"}
    assert len(rows) == 4


def test_a_mayor_holding_no_perks_keeps_one_row_with_a_null_perk(spark, day):
    # Mayor Nancy stands in when nobody is elected. Dropping her payload would lose the
    # record that no perk applied.
    write_election(day / "hr=20", election_payload(MOMENT_MS, ("nancy", "Nancy", []), None))

    rows = read_election(spark, str(day)).perks.collect()

    assert [(r.role, r.candidate_name, r.perk_name) for r in rows] == [("MAYOR", "Nancy", None)]


def test_a_payload_without_an_election_year_is_kept_with_a_null_year(spark, day):
    write_election(day / "hr=20", election_payload(MOMENT_MS, DIAZ, COLE, year=None))

    rows = read_election(spark, str(day)).perks.collect()

    assert len(rows) == 3
    assert {r.election_year for r in rows} == {None}


def test_the_running_election_is_not_carried(spark, day):
    write_election(day / "hr=20", election_payload(MOMENT_MS, DIAZ, COLE))

    names = {r.candidate_name for r in read_election(spark, str(day)).perks.collect()}

    assert names == {"Diaz", "Cole"}


def test_a_malformed_object_is_one_reject_beside_the_good_rows(spark, day):
    write_election(day / "hr=20", election_payload(MOMENT_MS, DIAZ, COLE))
    write_malformed(day / "hr=21")

    read = read_election(spark, str(day))

    assert read.perks.count() == 3
    rejects = read.rejects.collect()
    assert len(rejects) == 1
    assert rejects[0].object_key.endswith("1790629690394.json.gz")


def test_a_payload_without_a_mayor_is_a_reject(spark, day):
    write_election(day / "hr=20", {"success": True, "lastUpdated": MOMENT_MS, "current": {"year": 516}})

    read = read_election(spark, str(day))

    assert read.perks.count() == 0
    assert read.rejects.count() == 1


def test_a_day_of_only_malformed_objects_yields_no_rows(spark, day):
    write_malformed(day / "hr=20")

    read = read_election(spark, str(day))

    assert read.perks.count() == 0
    assert read.rejects.count() == 1
