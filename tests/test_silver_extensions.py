from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
import json

import pytest

from collector.core import bronze_key
from silver.extensions import build_extensions
from silver.job import TABLES
from tests.test_contracts import PAYLOAD, STORED_ELECTION

HOUR = 1797163200000


def freeze(root, sources):
    rows = []
    for source, stamp, doc in sources:
        key = bronze_key(source, stamp)
        data = gzip.compress(json.dumps(doc).encode(), mtime=0)
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        rows.append(dict(key=key, generation=str(stamp), sha256=hashlib.sha256(data).hexdigest()))
    manifest = root / "input.json"
    manifest.write_text(json.dumps(rows))
    return manifest


def book(t):
    doc = deepcopy(PAYLOAD)
    doc["lastUpdated"] = t
    return "bazaar", t, doc


def test_isolated_day_has_only_depth_and_restarts_after_gaps(con, tmp_path):
    manifest = freeze(tmp_path, [book(HOUR + s*1000) for s in (0, 20, 60, 3580, 3600)])
    out = tmp_path / "out"
    build_extensions(con, manifest, out, {"bazaar"})
    result = json.loads((out / "manifest.json").read_text())
    assert result["status"] == "complete" and result["inputs"] == {"bazaar": 5}
    assert len(TABLES) == 6
    assert len(result["files"]) == 2
    assert {x.relative_to(out).as_posix() for x in out.rglob("*.parquet")} == {
        f"depth/dt=2026-12-13/hr={h}/part-0.parquet" for h in ("12","13")}
    for file in result["files"]:
        path = out / file["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == file["sha256"]
        rel = con.read_parquet(str(path), hive_partitioning=False)
        assert rel.columns == ["product_id","side","first_ms","last_ms","observations","levels"]
        assert rel.count("*").fetchone()[0] == file["rows"]
    assert con.execute("""
        SELECT sum(observations), max(observations), count(*) FROM read_parquet(?)
    """, [str(out / "depth/**/*.parquet")]).fetchone() == (30, 2, 24)
    with pytest.raises(FileExistsError):
        build_extensions(con, manifest, out, {"bazaar"})


def test_separate_feeds_use_earliest_observation_and_keep_non_bazaar_items(con, tmp_path):
    t = STORED_ELECTION["lastUpdated"]
    manifest = freeze(tmp_path, [
        ("items", HOUR, {"lastUpdated":HOUR,"items":[{"id":"UNTRADED","name":"Other","material":"PAPER"}]}),
        ("election", t, STORED_ELECTION), book(HOUR)])
    seen = tmp_path / "seen.csv"
    seen.write_text("source,fetched_at,last_updated_ms\n" + "".join(
        f"election,{datetime.fromtimestamp((t+dt)/1000,timezone.utc).isoformat()},{t}\n" for dt in [2500,1000]))
    out = tmp_path / "out"
    build_extensions(con, manifest, out, {"election","items"}, seen)
    assert not (out/"depth").exists()
    def read(table):
        return con.read_parquet(str(out/table/"**/*.parquet"),hive_partitioning=False)
    assert read("catalogue").project("item_id").fetchall() == [("UNTRADED",)]
    assert read("ballots").project("election_year,first_seen_ms,votes").distinct().fetchall() == [(516,t+1000,None)]
    assert read("results").project("election_year").distinct().fetchall() == [(515,)]


@pytest.mark.parametrize("problem", ["checksum", "wrong_time", "duplicate", "missing", "wrong_hour"])
def test_invalid_input_does_not_publish_partial_results(con, tmp_path, problem):
    rows = [book(HOUR), book(HOUR + 3600000)]
    if problem == "wrong_time":
        rows[-1][2]["lastUpdated"] += 1
    if problem == "duplicate":
        rows.append(rows[-1])
    manifest = freeze(tmp_path, rows)
    members = json.loads(manifest.read_text())
    if problem == "checksum":
        members[-1]["sha256"] = "bad"
    if problem == "wrong_hour":
        members[-1]["key"] = members[-1]["key"].replace("hr=13", "hr=14")
    manifest.write_text(json.dumps(members))
    with pytest.raises(ValueError):
        build_extensions(con, manifest, tmp_path / "out", {"items" if problem=="missing" else "bazaar"})
    assert not (tmp_path / "out").exists()


def test_catalogue_duplicate_identity_rejected(con, tmp_path):
    items = [{"id":"A","name":"First"}, {"id":"A","name":"Second"}]
    manifest = freeze(tmp_path, [("items", HOUR, dict(lastUpdated=HOUR, items=items))])
    with pytest.raises(ValueError, match="identity"):
        build_extensions(con, manifest, tmp_path / "release", {"items"})
    assert not (tmp_path / "release").exists()


def test_no_seconds_as_milliseconds(con, tmp_path):
    manifest = freeze(tmp_path, [book(HOUR // 1000)])
    with pytest.raises(ValueError, match="milliseconds"):
        build_extensions(con, manifest, tmp_path / "release", {"bazaar"})


def test_interrupted_release_is_not_visible(con, tmp_path, monkeypatch):
    from silver import extensions

    manifest = freeze(tmp_path, [book(HOUR), book(HOUR + 3600000)])
    output = tmp_path / "release"
    original = extensions.write_depth

    def stop_after_write(db, files, target):
        original(db, files, target)
        assert not output.exists()
        if "hr=13" in target.parts:
            raise OSError("Interrupted")

    monkeypatch.setattr(extensions, "write_depth", stop_after_write)
    with pytest.raises(OSError, match="Interrupted"):
        build_extensions(con, manifest, output, {"bazaar"})
    assert not output.exists() and not list(tmp_path.glob(".extensions-*"))


def test_election_no_observation_is_not_a_known_ballot_time(con, tmp_path):
    stamp = STORED_ELECTION["lastUpdated"]
    manifest = freeze(tmp_path, [("election", stamp, STORED_ELECTION)])
    output = tmp_path / "release"
    build_extensions(con, manifest, output, {"election"})
    assert con.execute("SELECT count(*), count(first_seen_ms) FROM read_parquet(?)",
                       [str(output / "ballots/**/*.parquet")]).fetchone() == (2, 0)
