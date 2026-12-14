from datetime import timedelta

import pytest

from silver.extensions import build_extensions
from silver.job import build_silver, TABLES
from silver.integrated import build
from tests.test_extension_benchmark import DAY, STAMP, sample


def inputs(root):
    manifest = sample(root)
    seen = root / "seen.csv"
    seen.write_text(f"source,last_updated_ms,fetched_at\nelection,{STAMP},2026-09-28T23:59:00Z\n")
    return manifest, seen


def parquet(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*.parquet")}


def test_combined_matches_both_writers(con, tmp_path):
    lake = tmp_path / "lake"
    manifest, seen = inputs(lake)
    core, extra, out = (tmp_path / name for name in ["core", "extra", "trial"])
    counts = build_silver(con, str(lake/"bronze/bazaar"), str(lake/"bronze/items"),
                          str(lake/"bronze/election"), str(core), DAY)
    build_extensions(con, manifest, extra, {"bazaar", "election"}, seen)
    report = build(con, lake, DAY, out, seen)
    assert report["core"] == counts
    assert set(counts) == set(TABLES)
    assert parquet(out/"core") == parquet(core)
    assert parquet(out/"extensions") == parquet(extra)
    assert report["market_objects"] == 3
    assert not (lake/"silver").exists()
    with pytest.raises(FileExistsError):
        build(con, lake, DAY, out, seen)


@pytest.mark.parametrize("tables", [{"depth"}, {"ballots", "results"}, {"quotes"},
                                     {"snapshots", "exceptions"}, {"catalogue"}, {"election"}])
def test_selective(con, tmp_path, tables):
    lake = tmp_path / "lake"
    _, seen = inputs(lake)
    day = DAY - timedelta(days=1) if tables == {"catalogue"} else DAY
    out = tmp_path / "trial"
    build(con, lake, day, out, seen, tables)
    assert {path.split("/")[1] for path in parquet(out)} == tables
    assert not (out/"core/publications").exists()


def test_missing_seen_or_invalid_selection(con, tmp_path):
    lake = tmp_path / "lake"
    _, seen = inputs(lake)
    seen.write_text("source,last_updated_ms,fetched_at\n")
    for tables in [set(), {"unknown"}, {"ballots", "results"}]:
        with pytest.raises(ValueError):
            build(con, lake, DAY, tmp_path/"trial", seen, tables)
        assert not (tmp_path/"trial").exists()


def test_wrong_payload_aborts_and_connection_reusable(con, tmp_path):
    lake = tmp_path / "lake"
    _, seen = inputs(lake)
    path = next((lake/"bronze/bazaar").rglob("*.gz"))
    wrong = path.with_name(f"{int(path.name.split('.')[0])+1}.json.gz")
    path.rename(wrong)
    with pytest.raises(ValueError):
        build(con, lake, DAY, tmp_path/"trial", seen)
    assert not (tmp_path/"trial").exists()
    wrong.rename(path)
    build(con, lake, DAY, tmp_path/"trial", seen)


def test_misplaced_market_object_fails_closed(con, tmp_path):
    lake = tmp_path / "lake"
    _, seen = inputs(lake)
    path = next((lake/"bronze/bazaar").rglob("*.gz"))
    path.rename(path.parent.parent / path.name)
    with pytest.raises(ValueError):
        build(con, lake, DAY, tmp_path/"trial", seen)
    assert not (tmp_path/"trial").exists()


def test_no_catalogue_update_is_a_noop(con, tmp_path):
    lake = tmp_path / "lake"
    inputs(lake)
    out = tmp_path/"trial"
    report = build(con, lake, DAY, out, tables={"catalogue"})
    assert not (out/"extensions/manifest.json").exists()
    assert not report["extensions"]


def test_partial_election_cannot_be_consumed_as_complete(con, tmp_path):
    lake = tmp_path / "lake"
    _, seen = inputs(lake)
    out = tmp_path/"trial"
    report = build(con, lake, DAY, out, seen, {"ballots"})
    assert report["extensions"]["status"] == "partial"
    assert {path.split("/")[1] for path in parquet(out)} == {"ballots"}


def test_reject_output_inside_lake(con, tmp_path):
    lake = tmp_path / "lake"
    _, seen = inputs(lake)
    with pytest.raises(ValueError):
        build(con, lake, DAY, lake/"silver", seen)
    assert not (lake/"silver").exists()


def test_compare_written_files_detects_corruption(con, tmp_path):
    from analysis.verify_integrated_silver import verify

    lake = tmp_path / "lake"
    manifest, seen = inputs(lake)
    core, depth, trial = (tmp_path / name for name in ["core", "depth", "trial"])
    build_silver(con, str(lake/"bronze/bazaar"), str(lake/"bronze/items"),
                 str(lake/"bronze/election"), str(core), DAY)
    build_extensions(con, manifest, depth, {"bazaar"})
    build(con, lake, DAY, trial, seen)
    args = trial, core, manifest, depth/"manifest.json"
    assert verify(*args)["depth_hours"] == 2
    next((trial/"extensions/depth").rglob("*.parquet")).write_bytes(b"wrong")
    with pytest.raises(ValueError, match="Depth mismatch"):
        verify(*args)
    next((trial/"core/quotes").rglob("*.parquet")).write_bytes(b"wrong")
    with pytest.raises(ValueError, match="Core mismatch"):
        verify(*args)
