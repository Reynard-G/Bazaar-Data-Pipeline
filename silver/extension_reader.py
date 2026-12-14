"""Local reads from an immutable extension release and the matching input inventories."""

from hashlib import sha256
import json
from pathlib import Path

from silver.extensions import SOURCES, _first_seen, _inventory


class ExtensionReader:
    """Validate a local release once before reading it. Inputs must remain immutable."""

    def __init__(self, db, release: Path, inventory: Path, seen_csv: Path | None = None):
        self.db = db
        report = json.loads((release / "manifest.json").read_text())
        if report["version"] != 1 or report["status"] != "complete":
            raise ValueError("Unpublished release")
        sources = set(report["inputs"])
        if not sources <= SOURCES:
            raise ValueError("Unknown source")
        if sha256(inventory.read_bytes()).hexdigest() != report["inventory_sha256"]:
            raise ValueError("Mismatched inventory")
        groups, counts, digest = _inventory(inventory, sources)
        if digest != report["inventory_sha256"] or counts != report["inputs"]:
            raise ValueError("Mismatched inventory")
        if report["observations_sha256"] != (sha256(seen_csv.read_bytes()).hexdigest() if seen_csv else None):
            raise ValueError("Mismatched observation log")
        seen = _first_seen(seen_csv)
        self.index = {source: {} for source in sources}
        expected = set()
        tables = {"bazaar": ("depth",), "items": ("catalogue",), "election": ("ballots", "results")}
        for (source, partition), entries in groups.items():
            expected.update(f"{table}/{partition}/part-0.parquet" for table in tables[source])
            for _, stamp, _ in entries:
                self.index[source][stamp] = partition
        self.files = {}
        for record in report["files"]:
            name = record["path"]
            if name not in expected:
                raise ValueError(f"Unexpected or duplicate output {name}")
            expected.remove(name)
            path = release / name
            if sha256(path.read_bytes()).hexdigest() != record["sha256"]:
                raise ValueError(f"Output checksum mismatch for {name}")
            self.files[name] = path
        if expected:
            raise ValueError("Missing output partitions")
        self.seen = {stamp: seen.get(stamp) for stamp in self.index.get("election", {})}

    def _rows(self, table, partition, where, args):
        path = self.files[f"{table}/{partition}/part-0.parquet"]
        result = self.db.execute(f"SELECT * FROM read_parquet(?, hive_partitioning=false) WHERE {where}",
                                 [str(path), *args])
        fields = [column[0] for column in result.description]
        return [dict(zip(fields, row)) for row in result.fetchall()]

    def book_at(self, source_ms: int, product_id: str):
        """Exact source observation only. Backtests must account for delivery time separately."""
        partition = self.index["bazaar"].get(source_ms)
        if partition is None:
            return None
        rows = self._rows("depth", partition, "product_id = ? AND ? BETWEEN first_ms AND last_ms",
                          [product_id, source_ms])
        if not rows:
            return None
        sides = {r["side"]: r["levels"] for r in rows}
        if len(rows) != 2 or set(sides) != {"ask", "bid"}:
            raise ValueError("Overlapping or incomplete book")
        return sides

    def catalogue_version(self, source_ms: int):
        """Exact catalogue version by source time, including non-Bazaar items."""
        partition = self.index["items"].get(source_ms)
        if partition is None:
            return None
        return {r["item_id"]: r for r in self._rows("catalogue", partition, "source_ms = ?", [source_ms])}

    def ballot_at(self, decision_ms: int, *, max_age_ms: int = 3_600_000):
        """Latest observed ballot. None means unknown. An empty list means no candidates.

        Choose the snapshot before selecting its rows. A newer empty ballot
        must clear the previous slate. Never consult the final results.
        """
        known = (t for t, observed in self.seen.items()
                 if t <= decision_ms and observed is not None and observed <= decision_ms)
        stamp = max(known, default=None)
        if stamp is None or decision_ms - self.seen[stamp] > max_age_ms:
            return None
        if any(stamp < t <= decision_ms and observed is None for t, observed in self.seen.items()):
            return None
        return self._rows("ballots", self.index["election"][stamp],
                          "source_ms = ? AND first_seen_ms = ? ORDER BY candidate_key",
                          [stamp, self.seen[stamp]])
