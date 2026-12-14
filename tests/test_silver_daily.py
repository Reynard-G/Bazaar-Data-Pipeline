import json

import pytest
from google.api_core.exceptions import PreconditionFailed

from silver.daily import prepare, publish, fetch_observations
from silver.extension_reader import ExtensionReader
from tests.test_integrated_silver import DAY, STAMP, inputs

MARK = f"silver/publications/{DAY}.json"
EXT = f"silver/extensions/v1/days/{DAY}/manifest.json"
SEEN = "2026-09-28T23:59:00+00:00"


class Bucket:
    def __init__(self):
        self.objects = {}
        self.writes = []
        self.fail = None
        self.corrupt = None

    def get_blob(self, name):
        return self.blob(name) if name in self.objects else None

    def list_blobs(self, prefix):
        return [self.blob(k) for k in self.objects if k.startswith(prefix)]

    def blob(self, key):
        assert key.startswith("silver/")

        class Blob:
            name = key
            generation = self.objects.get(key, (0,))[0]

            def upload_from_string(blob, data, *, if_generation_match, checksum):
                if key == self.fail:
                    raise OSError("interrupted")
                assert checksum == "crc32c"
                if self.objects.get(key, (0,))[0] != if_generation_match:
                    raise PreconditionFailed("conflict")
                self.writes.append(key)
                blob.generation = len(self.writes)
                self.objects[key] = (blob.generation, data)

            def download_as_bytes(blob):
                if key == self.corrupt:
                    return b"bad"
                return self.objects[key][1]
        return Blob()


@pytest.fixture
def staged(con, tmp_path):
    lake = tmp_path/"lake"
    _, seen = inputs(lake)
    out = tmp_path/"out"
    prepare(con, lake, DAY, out, seen)
    return out


def test_release_compatible_with_backfill(con, staged):
    root = staged/"extensions"
    ExtensionReader(con, root, root/"input.json", root/"seen.csv")
    report = json.loads((root/"manifest.json").read_text())
    assert report["day"] == str(DAY)
    assert report["product_observations"] == 9
    assert len(report["bazaar_sha256"]) == 64
    assert report["inputs"] == {"bazaar": 3, "election": 1}


@pytest.mark.parametrize("failure", [EXT, f"silver/quotes/dt={DAY}/part-0.parquet"])
def test_retry_without_overwrite(staged, failure):
    bucket = Bucket()
    bucket.fail = failure
    with pytest.raises(OSError):
        publish(bucket, DAY, staged)
    assert json.loads(bucket.objects[MARK][1])["status"] == "publishing"
    assert EXT not in bucket.objects
    bucket.fail = None
    publish(bucket, DAY, staged)
    assert bucket.writes[0] == bucket.writes[-1] == MARK
    assert bucket.writes[-2] == EXT
    assert json.loads(bucket.objects[MARK][1])["status"] == "complete"
    before = bucket.objects.copy()
    publish(bucket, DAY, staged)
    assert bucket.objects == before
    assert len(bucket.writes) == len(before) + 1


def test_bad_readback_blocks_gold(staged):
    bucket = Bucket()
    bucket.corrupt = f"silver/snapshots/dt={DAY}/part-0.parquet"
    with pytest.raises(ValueError):
        publish(bucket, DAY, staged)
    assert json.loads(bucket.objects[MARK][1])["status"] == "publishing"
    assert EXT not in bucket.objects


def test_existing_core_only_day_and_conflict(staged):
    bucket = Bucket()
    publish(bucket, DAY, staged)
    bucket.objects = {k:v for k,v in bucket.objects.items() if not k.startswith("silver/extensions/")}
    before = bucket.objects.copy()
    publish(bucket, DAY, staged)
    assert EXT in bucket.objects
    assert all(bucket.objects[k] == v for k,v in before.items())
    key = f"silver/quotes/dt={DAY}/part-0.parquet"
    bucket.objects[key] = (123, b"conflicting data")
    before = bucket.objects.copy()
    with pytest.raises(ValueError):
        publish(bucket, DAY, staged)
    assert bucket.objects == before


def test_stray_parquet_refused(staged):
    bucket = Bucket()
    bucket.objects[f"silver/quotes/dt={DAY}/extra.parquet"] = (1,b"x")
    with pytest.raises(ValueError):
        publish(bucket, DAY, staged)
    assert not bucket.writes


def test_missing_observation_before_build(con, tmp_path):
    lake = tmp_path/"lake"
    _, seen = inputs(lake)
    seen.write_text("source,last_updated_ms,fetched_at\n")
    with pytest.raises(ValueError, match="observation"):
        prepare(con, lake, DAY, tmp_path/"out", seen)
    assert not (tmp_path/"out").exists()


def test_bounded_lookup_rejects_incomplete_result(tmp_path):
    class Session:
        complete = False

        def post(self, url, *, json, timeout):
            assert url.endswith("/queries")
            assert json["location"] == "us-central1"
            assert int(json["maximumBytesBilled"]) <= 32 * 2**20
            assert "MIN(" in json["query"] and "outcome" in json["query"]
            return self

        def raise_for_status(self):
            pass

        def json(self):
            return dict(jobComplete=self.complete, totalRows="2",
                        rows=[dict(f=[dict(v=src), dict(v=str(STAMP)), dict(v=SEEN)])
                              for src in ("election", "bazaar")])

    path = tmp_path/"seen.csv"
    session = Session()
    with pytest.raises(ValueError):
        fetch_observations(session, DAY, path)
    assert not path.exists()
    session.complete = True
    assert fetch_observations(session, DAY, path) == {("election", STAMP), ("bazaar", STAMP)}
    assert f"election,{STAMP},{SEEN}" in path.read_text()


def test_staging_damage_prevents_any_write(staged):
    bucket = Bucket()
    next((staged/"extensions/depth").rglob("*.parquet")).write_bytes(b"damaged")
    with pytest.raises(ValueError, match="Staged"):
        publish(bucket, DAY, staged)
    assert not bucket.objects


def test_missing_committed_file_is_not_silently_replaced(staged):
    bucket = Bucket()
    publish(bucket, DAY, staged)
    del bucket.objects[f"silver/quotes/dt={DAY}/part-0.parquet"]
    before = bucket.objects.copy()
    with pytest.raises(ValueError, match="Missing file"):
        publish(bucket, DAY, staged)
    assert before == bucket.objects


def test_interrupted_marker_transition_resumes(staged):
    bucket = Bucket()
    bucket.fail = EXT
    with pytest.raises(OSError):
        publish(bucket, DAY, staged)
    bucket.fail = MARK
    with pytest.raises(OSError):
        publish(bucket, DAY, staged)
    assert json.loads(bucket.objects[EXT][1])["status"] == "complete"
    assert json.loads(bucket.objects[MARK][1])["status"] == "publishing"
    bucket.fail = None
    publish(bucket, DAY, staged)
    assert bucket.writes[-2:] == [EXT, MARK]


def test_malformed_market_input_never_creates_release(con, tmp_path):
    import gzip
    import duckdb

    lake = tmp_path/"lake"
    _, seen = inputs(lake)
    path = next((lake/"bronze/bazaar").rglob("*.gz"))
    path.write_bytes(gzip.compress(b"{bad"))
    with pytest.raises((ValueError, duckdb.InvalidInputException)):
        prepare(con, lake, DAY, tmp_path/"out", seen)
    assert not (tmp_path/"out").exists()


def test_rehearsal_never_emits_gold_completion(tmp_path, capsys):
    from silver.daily import main

    lake = tmp_path/"lake"
    _, seen = inputs(lake)
    args = ["--lake", str(lake), "--date", str(DAY), "--seen", str(seen)]
    main(args)
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["message"] == "silver daily rehearsal complete"
    assert not (lake/"silver").exists()
    with pytest.raises(SystemExit):
        main(args + ["--publish"])


def test_workflow_dispatch_requires_cutover_and_closed_day(monkeypatch):
    from datetime import date
    from silver import dispatch

    calls = []
    monkeypatch.setattr(dispatch.job, "main", lambda args: calls.append(("legacy", args)))
    monkeypatch.setattr(dispatch.daily, "main", lambda args: calls.append(("daily", args)))
    today = date(2026, 12, 16)
    monkeypatch.delenv("SILVER_DAILY_FROM", raising=False)
    args = ["--lake=/lake"]
    with pytest.raises(ValueError):
        dispatch.main(args, today)
    monkeypatch.setenv("SILVER_DAILY_FROM", "2026-12-13")
    with pytest.raises(ValueError):
        dispatch.main(args, today)
    monkeypatch.setenv("SILVER_DAILY_FROM", "2026-12-15")
    for bad in [args+["--date=2026-12-16"], ["--lake=/other"]]:
        with pytest.raises(ValueError):
            dispatch.main(bad, today)
    assert not calls
    dispatch.main(args+["--date=2026-12-14"], today)
    dispatch.main(args, today)
    assert calls == [
        ("legacy", ["--lake=/lake", "--date=2026-12-14"]),
        ("daily", ["--lake=/lake", "--date=2026-12-15", "--publish"]),
    ]


@pytest.mark.parametrize("extra", [("bazaar", STAMP+40_000), ("items", STAMP), None])
def test_log_inventory_matches_actual_snapshots_including_gaps(con, tmp_path, extra):
    lake = tmp_path/"lake"
    _, seen = inputs(lake)
    expected = {("election", STAMP), ("bazaar", STAMP), ("bazaar", STAMP+20_000),
                ("bazaar", STAMP+3_600_000)}
    if extra:
        with pytest.raises(ValueError, match="collector inventory"):
            prepare(con, lake, DAY, tmp_path/"out", seen, expected | {extra})
        assert not (tmp_path/"out").exists()
    else:
        assert prepare(con, lake, DAY, tmp_path/"out", seen, expected)["core"]["snapshots"] == 3
