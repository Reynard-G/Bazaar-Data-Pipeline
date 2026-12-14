"""Build an isolated local Silver release from a frozen Bronze inventory.

Example: python -m silver.extensions manifest.json new-directory --sources items election
Completeness is relative to the supplied manifest, not nominal polling slots.
"""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from silver.candidates import candidate_rows, write_candidates
from silver.extension_tables import write_catalogue, write_depth
from silver.job import connect

SOURCES = {"bazaar", "items", "election"}


def _first_seen(path):
    earliest = {}
    if path:
        with path.open(newline="") as handle:
            for row in csv.DictReader(handle):
                if row["source"] != "election":
                    continue
                stamp = int(row["last_updated_ms"])
                dt = datetime.fromisoformat(row["fetched_at"])
                if dt.tzinfo is None:
                    raise ValueError("Observation time needs an explicit timezone")
                observed = int(dt.timestamp()) * 1000 + (dt.microsecond + 999) // 1000
                earliest[stamp] = min(earliest.get(stamp, observed), observed)
    return earliest


def _inventory(manifest, sources):
    groups = defaultdict(list)
    counts = Counter()
    keys = set()
    raw = manifest.read_bytes()
    for obj in json.loads(raw):
        key = obj["key"]
        _, source, *_ = key.split("/")
        if source not in sources:
            continue
        raw_stamp = Path(key).name.removesuffix(".json.gz")
        if not (len(raw_stamp) == 13 and raw_stamp.isascii() and raw_stamp.isdigit()):
            raise ValueError(f"Expected epoch milliseconds: {key}")
        stamp = int(raw_stamp)
        when = datetime.fromtimestamp(stamp // 1000, timezone.utc)
        folder = f"dt={when:%Y-%m-%d}"
        hour = f"hr={when:%H}"
        if key != f"bronze/{source}/{folder}/{hour}/{stamp}.json.gz" or key in keys:
            raise ValueError(f"Unexpected or duplicate key: {key}")
        keys.add(key)
        counts[source] += 1
        partition = f"{folder}/{hour}" if source == "bazaar" else folder
        groups[source, partition].append((manifest.parent / key, stamp, obj["sha256"]))
    if not sources or set(counts) != set(sources):
        raise ValueError("Missing requested source")
    return groups, counts, sha256(raw).hexdigest()


def _partition(db, source, group, root, partition, seen, *, quote_sink=None,
               candidate_tables=("ballots", "results")):
    def target(table):
        path = root / table / partition / "part-0.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    files = []
    elections = []
    for path, stamp, digest in sorted(group):
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Input checksum mismatch: {path}")
        if source == "election":
            doc = json.loads(gzip.decompress(data))
            if doc["lastUpdated"] != stamp or not doc.get("success"):
                raise ValueError(f"Invalid election: {path}")
            elections.append(doc)
        files.append(path)
    if source == "bazaar":
        if quote_sink is None:
            write_depth(db, files, target("depth"))
        else:
            write_depth(db, files, target("depth"), quote_sink)
    elif source == "items":
        catalogue = target("catalogue")
        write_catalogue(db, files, catalogue)
        versions = db.execute("""
            SELECT source_ms, count(*), count(DISTINCT item_id)
            FROM read_parquet(?, hive_partitioning=false) GROUP BY source_ms
        """, [str(catalogue)]).fetchall()
        if {v[0] for v in versions} != {stamp for _, stamp, _ in group} or any(n != u for _, n, u in versions):
            raise ValueError("Missing catalogue version or invalid item identity")
    else:
        for name in candidate_tables:
            rows = []
            for doc in elections:
                rows.extend(candidate_rows(doc, first_seen_ms=seen.get(doc["lastUpdated"]), results=name == "results"))
            write_candidates(db, rows, target(name))


def release_manifest(db, root, counts, digest, seen_csv):
    records = []
    for path in sorted(root.rglob("*.parquet")):
        rows = db.execute("SELECT count(*) FROM read_parquet(?, hive_partitioning=false)", [str(path)]).fetchone()[0]
        records.append(dict(path=path.relative_to(root).as_posix(), rows=rows,
                            bytes=path.stat().st_size, sha256=sha256(path.read_bytes()).hexdigest()))
    report = dict(version=1, status="complete", inventory_sha256=digest, inputs=counts, files=records,
                  observations_sha256=sha256(seen_csv.read_bytes()).hexdigest() if seen_csv else None)
    (root / "manifest.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def build_extensions(db, manifest, output, sources, seen_csv=None):
    """Stage beside a fresh destination on the same local filesystem."""
    if output.exists():
        raise FileExistsError(output)
    groups, counts, digest = _inventory(manifest, sources)
    seen = _first_seen(seen_csv)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".extensions-") as tmp:
        root = Path(tmp) / "release"

        for (source, partition), group in sorted(groups.items()):
            _partition(db, source, group, root, partition, seen)
        report = release_manifest(db, root, counts, digest, seen_csv)
        root.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sources", choices=sorted(SOURCES), nargs="+", required=True)
    parser.add_argument("--seen", type=Path, help="Collector observation CSV for ballot availability")
    args = parser.parse_args()
    with connect() as db:
        report = build_extensions(db, args.manifest, args.output, set(args.sources), args.seen)
    print("Verified", len(report["files"]), "Parquet files in", args.output)
