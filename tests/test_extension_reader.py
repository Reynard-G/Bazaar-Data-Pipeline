from copy import deepcopy
from datetime import datetime, timezone

import pytest

from silver.extensions import build_extensions
from silver.extension_reader import ExtensionReader
from tests.test_contracts import STORED_ELECTION
from tests.test_silver_extensions import HOUR, book, freeze


def test_observable_ballot_then_closed_then_unknown(con, tmp_path):
    ts = STORED_ELECTION["lastUpdated"]
    closed = deepcopy(STORED_ELECTION)
    closed.pop("current")
    closed["lastUpdated"] = ts + 3600000
    manifest = freeze(tmp_path, [("election", ts, STORED_ELECTION), ("election", ts + 3600000, closed)])
    csv = tmp_path / "observed.csv"
    csv.write_text("source,fetched_at,last_updated_ms\n" + "".join(
        f"election,{datetime.fromtimestamp((t+5000)/1000,timezone.utc).isoformat()},{t}\n"
        for t in [ts, ts + 3600000]))
    release = tmp_path / "release"
    build_extensions(con, manifest, release, {"election"}, csv)
    reader = ExtensionReader(con, release, manifest, csv)
    assert reader.ballot_at(ts + 4999) is None
    offered = reader.ballot_at(ts + 5000)
    assert len(offered) == 2 and all(row["votes"] is None for row in offered)
    assert all(row["stage"] == "ballot" and row["election_year"] == 516 for row in offered)
    assert reader.ballot_at(ts + 3604999) == offered
    assert reader.ballot_at(ts + 3605000) == []
    assert reader.ballot_at(ts + 7205001, max_age_ms=3600000) is None


def test_unknown_fetch_time_cannot_enter_model(con, tmp_path):
    ts = STORED_ELECTION["lastUpdated"]
    manifest = freeze(tmp_path, [("election", ts, STORED_ELECTION)])
    release = tmp_path / "release"
    build_extensions(con, manifest, release, {"election"})
    assert ExtensionReader(con, release, manifest).ballot_at(ts+10000) is None


def test_only_observed_books_can_be_looked_up(con, tmp_path):
    manifest = freeze(tmp_path, [book(HOUR), book(HOUR+20000)])
    release = tmp_path / "release"
    build_extensions(con, manifest, release, {"bazaar"})
    reader = ExtensionReader(con, release, manifest)
    assert reader.book_at(HOUR+5000, "ENCHANTED_DIAMOND") is None
    assert reader.book_at(HOUR, "MISSING") is None
    assert reader.book_at(HOUR, "OBSCURE_TROPHY_FISH") == {"ask": [], "bid": []}
    observed = reader.book_at(HOUR+20000, "ENCHANTED_DIAMOND")
    assert observed["ask"][0]["pricePerUnit"] == 1402.0
    assert observed["bid"][0]["pricePerUnit"] == 1310.5
    assert set(observed) == {"ask", "bid"}


def test_corruption_fails_closed(con, tmp_path):
    manifest = freeze(tmp_path, [book(HOUR)])
    release = tmp_path / "release"
    build_extensions(con, manifest, release, {"bazaar"})
    next(release.rglob("*.parquet")).write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        ExtensionReader(con, release, manifest)


def test_release_refuses_mismatched_inventory(con, tmp_path):
    manifest = freeze(tmp_path, [book(HOUR)])
    release = tmp_path / "release"
    build_extensions(con, manifest, release, {"bazaar"})
    manifest.write_text("[]")
    with pytest.raises(ValueError, match="inventory"):
        ExtensionReader(con, release, manifest)


def test_catalogue_version_excludes_future_changes(con, tmp_path):
    docs = [("items", t, dict(lastUpdated=t, items=[dict(id="X", name=name)]))
            for t, name in [(HOUR, "First"), (HOUR+60000, "Second")]]
    manifest = freeze(tmp_path, docs)
    release = tmp_path / "release"
    build_extensions(con, manifest, release, {"items"})
    reader = ExtensionReader(con, release, manifest)
    assert reader.catalogue_version(HOUR-1) is None
    assert reader.catalogue_version(HOUR)["X"]["name"] == "First"
    assert reader.catalogue_version(HOUR+60000)["X"]["name"] == "Second"
