"""Build an isolated local Silver trial. Never publish to the source lake."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timezone
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from silver.bronze import BronzeRead, rejects_table, stage_bronze
from silver.extension_benchmark import _copy
from silver.extension_reader import ExtensionReader
from silver.extensions import _first_seen, _inventory, _partition, release_manifest
from silver.job import TABLES, connect, write_core
from silver.quotes import encode_quotes
from silver.timestamps import from_epoch_ms

CANDIDATES = {"ballots", "results"}
ALL = set(TABLES) | CANDIDATES | {"depth", "catalogue"}


def _extensions(db, lake, day, root, seen_csv, tables, share):
    """Copy one immutable source group at a time. Hash and parse the same local bytes."""
    root.mkdir()
    members = []
    candidates = tables & CANDIDATES
    seen = _first_seen(seen_csv) if candidates else {}
    sources = set()
    if "depth" in tables:
        sources.add("bazaar")
    if "catalogue" in tables:
        sources.add("items")
    if candidates:
        sources.add("election")

    first_hour = True

    def append_quotes(books):
        nonlocal first_hour
        quotes = encode_quotes(books.project(f"""
            {from_epoch_ms('source_ms')} AS source_timestamp, product_id,
            asks AS sell_offers, bids AS buy_orders, quick_status, object_key
        """))
        if first_hour:
            quotes.query("batch", "CREATE TEMP TABLE integrated_quotes AS SELECT * FROM batch LIMIT 0")
            first_hour = False
        quotes.insert_into("integrated_quotes")

    observations = []
    for source in sorted(sources):
        folder = lake / f"bronze/{source}/dt={day}"
        files = sorted(folder.rglob("*.json.gz"))
        if not files:
            continue
        groups = groupby(files, key=lambda path: path.parent) if source == "bazaar" else [(folder, files)]
        for _, paths in groups:
            with TemporaryDirectory(dir=root.parent) as tmp:
                scratch = Path(tmp)
                with ThreadPoolExecutor(max_workers=8) as pool:
                    batch = list(pool.map(lambda p: _copy(lake, scratch, p), paths))
                inventory = scratch / "input.json"
                inventory.write_text(json.dumps(batch))
                partitions, _, _ = _inventory(inventory, {source})
                for (_, partition), entries in partitions.items():
                    if source == "election":
                        for _, stamp, _ in entries:
                            if stamp not in seen:
                                raise ValueError(f"Missing collector timestamp for {stamp}")
                            instant = datetime.fromtimestamp(seen[stamp] / 1000, timezone.utc)
                            observations.append(("election", stamp, instant.isoformat()))
                    _partition(db, source, entries, root, partition, seen,
                               quote_sink=append_quotes if share else None,
                               candidate_tables=sorted(candidates))
                members.extend(batch)
                if source == "bazaar" and partition.endswith(("=05", "=11", "=17", "=23")):
                    print(json.dumps(dict(message="hour staged", partition=partition, books=len(members))), flush=True)
    counts = Counter(m["key"].split("/")[1] for m in members)
    if "bazaar" in sources and not counts["bazaar"]:
        raise ValueError("Missing Bazaar books")
    if candidates and not observations:
        raise ValueError("Missing election observations")
    if not members:
        return {}
    log = None
    if observations:
        log = root / "seen.csv"
        with log.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["source", "last_updated_ms", "fetched_at"])
            writer.writerows(observations)
    inventory = root / "input.json"
    inventory.write_text(json.dumps(members))
    report = release_manifest(db, root, counts, sha256(inventory.read_bytes()).hexdigest(), log)
    if candidates and candidates != CANDIDATES:
        report["status"] = "partial"
        (root / "manifest.json").write_text(json.dumps(report))
    else:
        ExtensionReader(db, root, inventory, log)
    return report


def build(db, lake, day, output, seen_csv=None, tables=None):
    tables = ALL if tables is None else set(tables)
    if not tables or not tables <= ALL:
        raise ValueError("Unknown or empty table selection")
    if day >= datetime.now(timezone.utc).date():
        raise ValueError("Only closed UTC days")
    lake, output = lake.resolve(), output.resolve()
    if output.exists():
        raise FileExistsError(output)
    if output.is_relative_to(lake):
        raise ValueError("Choose an output outside the source lake")
    output.parent.mkdir(parents=True, exist_ok=True)
    core = tables.intersection(TABLES)
    market = core - {"election"}
    share = bool(market and "depth" in tables)
    with TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / "trial"
        root.mkdir()
        raw = lake / "bronze"
        bronze = None
        extra = {}
        if share and db.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'integrated_quotes'").fetchone()[0]:
            raise ValueError("Quote staging table already in use")
        try:
            if tables - core:
                extra = _extensions(db, lake, day, root/"extensions", seen_csv, tables, share)
            if share:
                quotes = db.table("integrated_quotes").project("* EXCLUDE (object_key)")
                bronze = BronzeRead(quotes, quotes.aggregate(
                    "source_timestamp, count(*) AS product_count", "source_timestamp"),
                    rejects_table(db, "bronze_rejects", []))
            elif market:
                bronze = stage_bronze(db, str(raw / f"bazaar/dt={day}"))
            counts = write_core(db, bronze, str(raw/"items"), str(raw/f"election/dt={day}"),
                                root/"core", day, sorted(core))
            objects = extra.get("inputs", {}).get("bazaar", counts.get("snapshots"))
            if share and "snapshots" in core and counts["snapshots"] != objects:
                raise ValueError("Snapshot coverage mismatch")
            result = dict(day=str(day), tables=sorted(tables), core=counts, market_objects=objects,
                          extensions=extra, mode="local-trial")
            (root / "trial.json").write_text(json.dumps(result, indent=2))
            root.rename(output)
            return result
        finally:
            if share:
                db.execute("DROP TABLE IF EXISTS temp.integrated_quotes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake", type=Path, required=True)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seen", type=Path)
    parser.add_argument("--tables", type=lambda value: value.split(","))
    args = parser.parse_args()
    with connect() as db:
        print(json.dumps(build(db, args.lake, args.date, args.output, args.seen, args.tables)))
