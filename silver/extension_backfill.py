"""One frozen day per Cloud Run task, with an independent create-only publication."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from google.api_core.exceptions import PreconditionFailed
from google.cloud import storage

from silver.extension_benchmark import _copy, fingerprint
from silver.extension_reader import ExtensionReader
from silver.extensions import build_extensions
from silver.job import connect
from silver.memory import MemoryProbe

PREFIX = "silver/extensions/v1"
BUCKET = "skyblock-market-analytics-bazaar-lake"


def task_day(start, end, index, count, today):
    if end >= today or count != (end - start).days + 1 or not 0 <= index < count:
        raise ValueError("Expected one task per closed UTC day")
    return start + timedelta(days=index)


def reference_keys(day, refs):
    # The initial catalogue predates our first Bazaar partition by one UTC day.
    return sorted(k for k in refs if f"/dt={day}/" in k or
                  (day == date(2026, 9, 18) and k.startswith("bronze/items/dt=2026-09-17/")))


def build_day(db, lake, day, refs, out, expected=None):
    out.mkdir()
    keys = reference_keys(day, refs)
    elections = [k for k in keys if k.startswith("bronze/election/")]
    seen = None
    if elections:
        seen = out / "seen.csv"
        with seen.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["source", "last_updated_ms", "fetched_at"])
            for key in elections:
                if not refs[key]:
                    raise ValueError(f"No collector timestamp for {key}")
                writer.writerow(["election", Path(key).name.split(".")[0], refs[key]])

    snapshots = lake / f"silver/snapshots/dt={day}/part-0.parquet"
    baseline = db.execute("""
        SELECT snapshot_id, product_count FROM read_parquet(?, hive_partitioning=false)
        ORDER BY snapshot_id
    """, [str(snapshots)]).fetchall()
    books = sorted((lake / f"bronze/bazaar/dt={day}").glob("hr=*/*.json.gz"))
    if not books or [int(p.name.split(".")[0]) for p in books] != [t for t, _ in baseline]:
        raise ValueError(f"Bronze and Silver snapshot IDs differ on {day}")
    groups = [[lake / k for k in keys]] if keys else []
    for hour in sorted({p.parent for p in books}):
        groups.append([p for p in books if p.parent == hour])

    members, files = [], []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for paths in groups:
            with TemporaryDirectory(dir=out.parent) as tmp:
                root = Path(tmp)
                batch = list(pool.map(lambda path: _copy(lake, root, path), paths))
                members.extend(batch)
                inventory = root / "input.json"
                inventory.write_text(json.dumps(batch))
                sources = {r["key"].split("/")[1] for r in batch}
                report = build_extensions(db, inventory, root/"out", sources, seen)
                for record in report["files"]:
                    target = out / record["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    (root / "out" / record["path"]).rename(target)
                    files.append(record)
                if paths[-1].parent.name in {"hr=05", "hr=11", "hr=17", "hr=23"}:
                    print(json.dumps(dict(message="staged", day=str(day),
                                          through=paths[-1].parent.name)), flush=True)

    digest = fingerprint((m["key"], m["sha256"]) for m in members if "/bazaar/" in m["key"])
    if expected and digest != expected:
        raise ValueError("Frozen Bazaar inventory mismatch")
    observations = sum(n for _, n in baseline)
    sides = dict(db.execute("""
        SELECT side, sum(observations) FROM read_parquet(?, hive_partitioning=false) GROUP BY side
    """, [str(out / "depth/**/*.parquet")]).fetchall())
    if sides != {"ask": observations, "bid": observations}:
        raise ValueError("Depth does not cover Silver product counts")

    inventory = out / "input.json"
    inventory.write_text(json.dumps(members, separators=(",", ":")))
    result = dict(version=1, status="complete", day=str(day), bazaar_sha256=digest,
                  product_observations=observations, inputs=Counter(m["key"].split("/")[1] for m in members),
                  files=sorted(files, key=lambda r: r["path"]),
                  inventory_sha256=sha256(inventory.read_bytes()).hexdigest(),
                  observations_sha256=sha256(seen.read_bytes()).hexdigest() if seen else None)
    (out / "manifest.json").write_text(json.dumps(result, sort_keys=True) + "\n")
    ExtensionReader(db, out, inventory, seen)
    return result


def publish(bucket, day, out):
    """An interrupted attempt may resume only if the existing bytes match exactly."""
    manifest = out / "manifest.json"
    paths = sorted(p for p in out.rglob("*") if p.is_file() and p != manifest)
    for path in [*paths, manifest]:
        blob = bucket.blob(f"{PREFIX}/days/{day}/{path.relative_to(out).as_posix()}")
        data = path.read_bytes()
        try:
            blob.upload_from_string(data, if_generation_match=0, checksum="crc32c")
        except PreconditionFailed:
            pass  # Never replace an existing object, even on a retry.
        if blob.download_as_bytes() != data:
            raise ValueError(f"Readback mismatch for {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--references", required=True)
    parser.add_argument("--expected")
    args = parser.parse_args()
    day = task_day(args.start, args.end, int(os.environ["CLOUD_RUN_TASK_INDEX"]),
                   int(os.environ["CLOUD_RUN_TASK_COUNT"]), datetime.now(timezone.utc).date())
    lake = Path("/lake")
    raw = (lake / PREFIX / "inputs" / f"{args.references}.json").read_bytes()
    if sha256(raw).hexdigest() != args.references:
        raise ValueError("Reference inventory mismatch")
    probe = MemoryProbe()
    probe.start()
    try:
        with TemporaryDirectory(dir="/tmp") as tmp, connect() as db:
            out = Path(tmp) / "day"
            result = build_day(db, lake, day, json.loads(raw), out, args.expected)
            publish(storage.Client().bucket(BUCKET), day, out)
    finally:
        memory = probe.stop()
    print(json.dumps(dict(message="extensions verified", day=str(day), inputs=result["inputs"],
                          files=len(result["files"]), products=result["product_observations"],
                          **memory)), flush=True)


if __name__ == "__main__":
    main()
