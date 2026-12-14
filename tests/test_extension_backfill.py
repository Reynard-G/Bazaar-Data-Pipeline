from datetime import date, timedelta
import json

from google.api_core.exceptions import PreconditionFailed
import pytest

from silver.extension_backfill import build_day, publish, task_day
from silver.extension_reader import ExtensionReader
from tests.test_extension_benchmark import DAY, ITEMS, STAMP, sample


def test_task_bounds():
    tomorrow = DAY + timedelta(days=1)
    assert task_day(DAY, DAY, 0, 1, tomorrow) == DAY
    assert task_day(DAY, tomorrow, 1, 2, tomorrow + timedelta(days=1)) == tomorrow
    for index, count in [(0, 2), (1, 1), (-1, 1)]:
        with pytest.raises(ValueError):
            task_day(DAY, DAY, index, count, tomorrow)
    with pytest.raises(ValueError):
        task_day(DAY, tomorrow, 0, 2, tomorrow)


def setup_lake(con, lake, n=3, products=3):
    data = json.loads(sample(lake).read_text())
    p = lake / f"silver/snapshots/dt={DAY}/part-0.parquet"
    p.parent.mkdir(parents=True)
    times = [STAMP, STAMP + 20_000, STAMP + 3600_000][:n]
    con.sql(f"SELECT unnest({times}) AS snapshot_id, {products} AS product_count").write_parquet(str(p))
    return {r["key"]: "2026-09-28T15:00:00Z" if "/election/" in r["key"] else None
            for r in data if "/bazaar/" not in r["key"]}


def test_round_trip_partial_day(con, tmp_path):
    lake = tmp_path / "lake"
    refs = setup_lake(con, lake)
    out = tmp_path / "new"
    report = build_day(con, lake, DAY, refs, out)
    assert report["inputs"] == {"bazaar": 3, "election": 1}
    assert report["product_observations"] == 9
    assert len(report["files"]) == 4
    reader = ExtensionReader(con, out, out/"input.json", out/"seen.csv")
    assert reader.seen[STAMP] is not None
    assert reader.book_at(STAMP+40_000, "A") is None
    assert not (lake/"silver/extensions").exists()


def test_before_election_with_initial_catalogue(con, tmp_path):
    lake = tmp_path / "lake"
    refs = setup_lake(con, lake)
    out = tmp_path / "new"
    refs = {k: v for k,v in refs.items() if "/items/" in k}
    day = date(2026, 9, 18)
    # The first market date also owns the preceding catalogue version.
    from silver.extension_backfill import reference_keys
    key = "bronze/items/dt=2026-09-17/hr=23/1789686143064.json.gz"
    assert reference_keys(day, {key: None}) == [key]
    assert reference_keys(DAY, {key: None}) == []
    report = build_day(con, lake, DAY, refs, out)
    assert report["inputs"] == {"bazaar": 3}
    assert not (out/"seen.csv").exists()


@pytest.mark.parametrize("problem", ["missing", "count", "fingerprint", "seen"])
def test_incomplete_day_never_published(con, tmp_path, problem):
    lake = tmp_path / "lake"
    refs = setup_lake(con, lake, n=2 if problem == "missing" else 3,
                      products=4 if problem == "count" else 3)
    if problem == "seen":
        refs = dict.fromkeys(refs)
    out = tmp_path / "new"
    with pytest.raises(ValueError):
        build_day(con, lake, DAY, refs, out, "bad" if problem == "fingerprint" else None)
    assert not (out/"manifest.json").exists()


class Bucket:
    def __init__(self):
        self.data = {}
        self.corrupt = False

    def blob(self, name):
        assert name.startswith(f"silver/extensions/v1/days/{DAY}/")
        class Blob:
            def upload_from_string(_, data, *, if_generation_match, checksum):
                assert if_generation_match == 0 and checksum == "crc32c"
                if name in self.data:
                    raise PreconditionFailed("exists")
                self.data[name] = data

            def download_as_bytes(_):
                return b"wrong" if self.corrupt else self.data[name]
        return Blob()


def test_resume_create_only_with_manifest_last(con, tmp_path):
    lake, out = tmp_path/"lake", tmp_path/"new"
    build_day(con, lake, DAY, setup_lake(con, lake), out)
    bucket = Bucket()
    bucket.corrupt = True
    with pytest.raises(ValueError):
        publish(bucket, DAY, out)
    assert not any(k.endswith("manifest.json") for k in bucket.data)
    bucket.corrupt = False
    publish(bucket, DAY, out)
    assert list(bucket.data)[-1].endswith("/manifest.json")
    before = bucket.data.copy()
    publish(bucket, DAY, out)
    assert bucket.data == before
    (out/"input.json").write_bytes(b"changed")
    with pytest.raises(ValueError):
        publish(bucket, DAY, out)
    assert bucket.data == before
