"""Prepare a complete modular Silver day and conditionally publish verified files."""

import argparse
import csv
from datetime import date, datetime, timedelta, timezone
from hashlib import file_digest, sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from google.api_core.exceptions import PreconditionFailed

from silver.extension_backfill import BUCKET, PREFIX
from silver.extension_benchmark import fingerprint
from silver.extension_reader import ExtensionReader
from silver.extensions import _first_seen
from silver.integrated import ALL, build
from silver.job import TABLES, completion_record, connect
from silver.memory import MemoryProbe
from silver.write import PARTITION_FILE

PROJECT = "skyblock-market-analytics"
FIRST_NEW_DAY = date(2026, 12, 14)


def fetch_observations(session, day, path):
    """One bounded query. Never consume a partial page or a still-running job."""
    query = """
        SELECT jsonPayload.source AS feed, CAST(jsonPayload.last_updated_ms AS INT64) AS stamp,
               FORMAT_TIMESTAMP('%FT%H:%M:%E6SZ', MIN(TIMESTAMP(jsonPayload.fetched_at))) AS observed
        FROM `skyblock-market-analytics.ops.run_googleapis_com_stdout`
        WHERE timestamp >= TIMESTAMP(@day)
          AND timestamp < TIMESTAMP_ADD(TIMESTAMP(@day), INTERVAL 2 DAY)
          AND resource.type = 'cloud_run_revision'
          AND resource.labels.service_name = 'bazaar-collector'
          AND jsonPayload.source IN ('election', 'items', 'bazaar') AND jsonPayload.outcome = 'stored'
          AND DATE(TIMESTAMP_MILLIS(CAST(jsonPayload.last_updated_ms AS INT64))) = @day
        GROUP BY feed, stamp ORDER BY feed, stamp
    """
    body = dict(query=query, useLegacySql=False, location="us-central1", timeoutMs=30000,
                maximumBytesBilled=str(32 * 2**20), parameterMode="NAMED",
                queryParameters=[dict(name="day", parameterType=dict(type="DATE"),
                                      parameterValue=dict(value=str(day)))])
    response = session.post(f"https://bigquery.googleapis.com/bigquery/v2/projects/{PROJECT}/queries",
                            json=body, timeout=45)
    response.raise_for_status()
    result = response.json()
    rows = result.get("rows", [])
    if (not result.get("jobComplete") or result.get("pageToken") or result.get("errors")
            or not rows or len(rows) != int(result["totalRows"])):
        raise ValueError("Incomplete election observations")
    expected = set()
    with path.open("x", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source", "last_updated_ms", "fetched_at"])
        for row in rows:
            feed, stamp, observed = (item["v"] for item in row["f"])
            expected.add((feed, int(stamp)))
            if feed == "election":
                writer.writerow([feed, int(stamp), observed])
    return expected


def _digest(path):
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def _parts(day):
    return [f"{table}/dt={day}/{PARTITION_FILE}" for table in TABLES]


def prepare(db, lake, day, out, seen, expected=None):
    """Check source and output coverage before exposing the prepared directory."""
    if out.exists() or out.resolve().is_relative_to(lake.resolve()):
        raise ValueError("Expected a fresh output outside the lake")
    if expected is not None:
        found = {(source, int(path.name.split(".")[0]))
                 for source in ("bazaar", "items", "election")
                 for path in (lake/f"bronze/{source}/dt={day}").rglob("*.json.gz")}
        if found != expected:
            raise ValueError(f"Bronze differs from collector inventory: {len(expected-found)} missing, "
                             f"{len(found-expected)} unlogged")
    stamps = _first_seen(seen)
    observed = {t for t in stamps if datetime.fromtimestamp(t // 1000, timezone.utc).date() == day}
    elections = {int(p.name.split(".")[0]) for p in (lake/f"bronze/election/dt={day}").rglob("*.json.gz")}
    if not elections or observed != elections:
        raise ValueError("Election observation inventory differs from Bronze")
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)/"daily"
        result = build(db, lake, day, stage, seen)
        root = stage/"extensions"
        members = json.loads((root/"input.json").read_text())
        staged = {(m["key"].split("/")[1], int(Path(m["key"]).name.split(".")[0])) for m in members}
        if expected is not None and staged != expected:
            raise ValueError("Staged inputs differ from collector inventory")
        books = [(m["key"], m["sha256"]) for m in members if "/bazaar/" in m["key"]]
        snapshots = stage/f"core/snapshots/dt={day}/{PARTITION_FILE}"
        ids, products = db.execute("""
            SELECT list(snapshot_id ORDER BY snapshot_id), sum(product_count)
            FROM read_parquet(?, hive_partitioning=false)
        """, [str(snapshots)]).fetchone()
        if not ids or ids != sorted(int(Path(k).name.split(".")[0]) for k, _ in books):
            raise ValueError("Market snapshot inventory mismatch")
        sides = dict(db.execute("""
            SELECT side, sum(observations) FROM read_parquet(?, hive_partitioning=false) GROUP BY side
        """, [str(root/"depth/**/*.parquet")]).fetchall())
        if result["core"]["quotes"] != products or sides != {"ask": products, "bid": products}:
            raise ValueError("Quote and depth coverage mismatch")
        report = result["extensions"]
        report.update(day=str(day), product_observations=products, bazaar_sha256=fingerprint(books))
        (root/"manifest.json").write_text(json.dumps(report, sort_keys=True) + "\n")
        reader = ExtensionReader(db, root, root/"input.json", root/"seen.csv")
        if set(reader.seen) != observed:
            raise ValueError("Election inputs changed during build")
        result["mode"] = "daily"
        result["checksums"] = {p.relative_to(stage).as_posix(): _digest(p)
                               for p in stage.rglob("*") if p.is_file() and p != stage/"trial.json"}
        (stage/"trial.json").write_text(json.dumps(result, sort_keys=True))
        stage.rename(out)
    return result


def _put(bucket, name, data, generation=0):
    blob = bucket.blob(name)
    try:
        blob.upload_from_string(data, if_generation_match=generation, checksum="crc32c")
    except PreconditionFailed:
        # A retry or concurrent identical writer may already have installed it.
        blob = bucket.get_blob(name)
    if blob is None or blob.download_as_bytes() != data:
        raise ValueError(f"Publication conflict or readback mismatch: {name}")
    return blob.generation


def publish(bucket, day, stage):
    """One writer per date. Only the publishing marker can be replaced."""
    result = json.loads((stage/"trial.json").read_text())
    counts = result["core"]
    report = result["extensions"]
    if (result["mode"] != "daily" or result["day"] != str(day) or set(result["tables"]) != ALL
            or set(counts) != set(TABLES) or not counts["snapshots"] or report["status"] != "complete"
            or report["day"] != str(day) or report["product_observations"] != counts["quotes"]):
        raise ValueError("Expected a complete daily release")
    marker = f"silver/publications/{day}.json"
    base = f"{PREFIX}/days/{day}/"
    core = {"silver/"+key: "core/"+key for key in _parts(day)}
    paths = [r["path"] for r in report["files"]] + ["input.json", "seen.csv", "manifest.json"]
    extra = {base+key: "extensions/"+key for key in paths}
    files = {**core, **extra}
    for name, rel in files.items():
        path = stage/rel
        if not path.resolve().is_relative_to(stage.resolve()) or _digest(path) != result["checksums"][rel]:
            raise ValueError(f"Staged data changed: {name}")
    for name in core:
        prefix = name.rsplit("/", 1)[0] + "/"
        if any(b.name != name and b.name.endswith(".parquet") for b in bucket.list_blobs(prefix=prefix)):
            raise ValueError(f"Unexpected core partition file under {prefix}")
    if any(b.name not in extra and not b.name.endswith("/") for b in bucket.list_blobs(prefix=base)):
        raise ValueError("Unexpected extension files")

    def state(status):
        return dict(dt=str(day), status=status, **counts)

    current = bucket.get_blob(marker)
    prior = json.loads(current.download_as_bytes()) if current else None
    complete = prior == state("complete")
    if current and not complete and prior != state("publishing"):
        raise ValueError("Existing publication metadata conflicts with this build")
    published = bucket.get_blob(base+"manifest.json") is not None
    pending = []
    for name, rel in files.items():
        existing = bucket.get_blob(name)
        if existing:
            if sha256(existing.download_as_bytes()).hexdigest() != result["checksums"][rel]:
                raise ValueError(f"Conflicting published data: {name}")
        elif (name in core and complete) or (name in extra and published):
            raise ValueError(f"Missing file in completed publication: {name}")
        else:
            pending.append(name)
    if not current:
        generation = _put(bucket, marker, json.dumps(state("publishing")).encode())
    else:
        generation = current.generation
    for name in pending:
        _put(bucket, name, (stage/files[name]).read_bytes())
    if not complete:
        _put(bucket, marker, json.dumps(state("complete")).encode(), generation)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake", required=True, type=Path)
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--seen", type=Path)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args(argv)
    today = datetime.now(timezone.utc).date()
    day = args.date or today - timedelta(days=1)
    if day >= today:
        parser.error("Only closed UTC days")
    if args.publish and (day < FIRST_NEW_DAY or args.lake.resolve() != Path("/lake") or args.seen):
        parser.error("Publishing requires the mounted lake, live observations and a post-backfill day")
    started = monotonic()
    probe = MemoryProbe()
    probe.start()
    try:
        with TemporaryDirectory() as tmp, connect() as db:
            expected = None
            seen = args.seen
            if seen is None:
                import google.auth
                from google.auth.transport.requests import AuthorizedSession
                seen = Path(tmp)/"observed.csv"
                credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/bigquery"])
                with AuthorizedSession(credentials) as session:
                    expected = fetch_observations(session, day, seen)
            stage = Path(tmp)/"stage"
            result = prepare(db, args.lake, day, stage, seen, expected)
            if args.publish:
                from google.cloud import storage
                publish(storage.Client(project=PROJECT).bucket(BUCKET), day, stage)
    finally:
        memory = probe.stop()
    record = completion_record(day, monotonic()-started, result["core"], memory)
    if not args.publish:
        record["message"] = "silver daily rehearsal complete"
    print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
