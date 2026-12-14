from datetime import date
import json

import pytest

from silver.extension_benchmark import run, fingerprint
from silver.extensions import build_extensions
from tests.test_silver_extensions import book, freeze
from tests.test_contracts import STORED_ELECTION


DAY = date(2026, 9, 28)
STAMP = STORED_ELECTION["lastUpdated"]
ITEMS = STAMP - 86_400_000


def sample(root):
    return freeze(root, [
        book(STAMP), book(STAMP + 20_000), book(STAMP + 3600_000),
        ("election", STAMP, STORED_ELECTION),
        ("items", ITEMS, dict(lastUpdated=ITEMS, items=[dict(id="A", name="Item")])),
    ])


def test_benchmark_matches_local_without_writing_to_lake(con, tmp_path):
    lake = tmp_path / "lake"
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    manifest = sample(lake)
    snapshot = {p: p.read_bytes() for p in lake.rglob("*") if p.is_file()}
    local = build_extensions(con, manifest, tmp_path / "local", {"bazaar"})
    expected = fingerprint((r["key"], r["sha256"]) for r in json.loads(manifest.read_text())
                           if r["key"].startswith("bronze/bazaar/"))
    report = run(con, lake, DAY, ITEMS, expected, scratch)
    assert report["depth_hashes"] == [r["sha256"] for r in local["files"]]
    assert report["rows"] == dict(depth=12, ballots=2, results=2, catalogue=1)
    assert report["objects"] == 5 and report["books"] == 3
    assert report["book_bytes"] == sum(len(v) for p,v in snapshot.items() if "bazaar" in p.parts)
    assert {p: p.read_bytes() for p in lake.rglob("*") if p.is_file()} == snapshot
    assert not list(scratch.iterdir())


def test_wrong_inventory_fails_even_with_correct_day(con, tmp_path):
    sample(tmp_path)
    with pytest.raises(ValueError, match="inventory"):
        run(con, tmp_path, DAY, ITEMS, "wrong", tmp_path)


def test_future_catalogue_refused(con, tmp_path):
    with pytest.raises(ValueError, match="catalogue"):
        run(con, tmp_path, DAY, STAMP+86_400_000, "wrong", tmp_path)
