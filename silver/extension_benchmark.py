"""Measure one frozen day of extensions with a read-only lake and ephemeral output."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from silver.extensions import build_extensions
from silver.job import connect
from silver.memory import MemoryProbe


def fingerprint(pairs):
    """Identify the ordered object names and compressed bytes, independent of mount point."""
    return sha256(json.dumps(sorted(pairs), separators=(",", ":")).encode()).hexdigest()


def _copy(lake, scratch, path):
    key = path.relative_to(lake)
    target = scratch / key
    target.parent.mkdir(parents=True, exist_ok=True)
    data = path.read_bytes()
    target.write_bytes(data)
    return dict(key=key.as_posix(), size=len(data), sha256=sha256(data).hexdigest())


def run(db, lake, day, catalogue_ms, expected, scratch):
    start = perf_counter()
    catalogue = datetime.fromtimestamp(catalogue_ms // 1000, timezone.utc)
    if catalogue.date() > day:
        raise ValueError("Future catalogue")
    items = lake / f"bronze/items/dt={catalogue:%Y-%m-%d}/hr={catalogue:%H}/{catalogue_ms}.json.gz"
    elections = sorted((lake / f"bronze/election/dt={day}").glob("hr=*/*.json.gz"))
    if not elections:
        raise ValueError("No election sample for reference benchmark")
    groups = [("reference", [items, *elections], {"items", "election"})]
    for hour in range(24):
        files = sorted((lake / f"bronze/bazaar/dt={day}/hr={hour:02}").glob("*.json.gz"))
        if files:
            groups.append((hour, files, {"bazaar"}))
    inventory, hashes = [], []
    rows, sizes = Counter(), Counter()
    objects = book_bytes = read_seconds = build_seconds = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for part, files, sources in groups:
            with TemporaryDirectory(dir=scratch) as work:
                root = Path(work)
                before = perf_counter()
                members = list(pool.map(lambda path: _copy(lake, root, path), files))
                objects += len(members)
                if "bazaar" in sources:
                    inventory.extend((m["key"], m["sha256"]) for m in members)
                    book_bytes += sum(m["size"] for m in members)
                manifest = root / "input.json"
                manifest.write_text(json.dumps(members))
                staged = perf_counter()
                release = build_extensions(db, manifest, root / "out", sources)
                finished = perf_counter()
                read_seconds += staged - before
                build_seconds += finished - staged
                for entry in release["files"]:
                    table = entry["path"].split("/")[0]
                    rows[table] += entry["rows"]
                    sizes[table] += entry["bytes"]
                    if table == "depth":
                        hashes.append(entry["sha256"])
                print(json.dumps(dict(message="extension progress", part=str(part),
                                      books=len(inventory), read_s=round(staged-before, 3),
                                      write_s=round(finished-staged, 3))), flush=True)
    if not inventory or fingerprint(inventory) != expected:
        raise ValueError("Frozen Bazaar inventory mismatch")
    return dict(message="extension benchmark complete", day=str(day), objects=objects,
                books=len(inventory), book_bytes=book_bytes, inventory_sha256=expected,
                rows=rows, sizes=sizes, depth_hashes=hashes, read_s=round(read_seconds, 3),
                write_s=round(build_seconds, 3), elapsed_s=round(perf_counter()-start, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake", type=Path, required=True)
    parser.add_argument("--day", type=date.fromisoformat, required=True)
    parser.add_argument("--catalogue-ms", type=int, required=True)
    parser.add_argument("--expected", required=True)
    args = parser.parse_args()
    probe = MemoryProbe()
    probe.start()
    try:
        with connect() as db:
            result = run(db, args.lake, args.day, args.catalogue_ms, args.expected, Path("/tmp"))
    finally:
        memory = probe.stop()
    print(json.dumps({**result, **memory}), flush=True)
