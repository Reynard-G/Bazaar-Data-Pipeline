"""Read-only Cloud Run comparison of a frozen day with its published Silver files."""

from collections import Counter
from datetime import date
from hashlib import file_digest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from silver.extension_benchmark import fingerprint
from silver.integrated import build
from silver.job import TABLES, connect
from silver.memory import MemoryProbe
from silver.write import PARTITION_FILE


def digest(path):
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def compare(lake, day, trial, result):
    silver = lake / "silver"
    marker = json.loads((silver/f"publications/{day}.json").read_text())
    if marker["status"] != "complete" or marker["dt"] != str(day):
        raise ValueError("Core publication incomplete")
    for table in TABLES:
        part = Path(table)/f"dt={day}"/PARTITION_FILE
        if marker[table] != result["core"][table] or digest(silver/part) != digest(trial/"core"/part):
            raise ValueError(f"Core mismatch: {table}")
    ref = silver/f"extensions/v1/days/{day}"
    expected = json.loads((ref/"manifest.json").read_text())
    actual = result["extensions"]
    if (expected["status"] != "complete" or expected["version"] != 1 or expected["day"] != str(day)
            or expected["inputs"] != actual["inputs"] or expected["files"] != actual["files"]
            or digest(ref/"input.json") != expected["inventory_sha256"]):
        raise ValueError("Extension manifest mismatch")

    def inputs(folder):
        return fingerprint((m["key"], m["sha256"]) for m in json.loads((folder/"input.json").read_text()))

    if inputs(ref) != inputs(trial/"extensions"):
        raise ValueError("Source inventory changed")
    counts = Counter()
    for record in actual["files"]:
        name = record["path"]
        if digest(ref/name) != record["sha256"] or digest(trial/"extensions"/name) != record["sha256"]:
            raise ValueError(f"Extension mismatch: {name}")
        counts[name.split("/")[0]] += record["rows"]
    return counts


def main():
    lake = Path("/lake")
    day = date(2026, 12, 13)
    refs = lake/"silver/extensions/v1/days"
    ref = refs/str(day)
    seen = ref/"seen.csv"
    if (digest(ref/"manifest.json") != "674d627733b1b5fa3919d92be105e0fce365b9453204715875b11b4682581038"
            or digest(seen) != json.loads((ref/"manifest.json").read_text())["observations_sha256"]):
        raise ValueError("Frozen reference changed")
    start = perf_counter()
    probe = MemoryProbe()
    probe.start()
    try:
        with TemporaryDirectory(dir="/tmp") as tmp, connect() as db:
            trial = Path(tmp)/"combined"
            result = build(db, lake, day, trial, seen)
            built = perf_counter()
            counts = compare(lake, day, trial, result)
            print(json.dumps(dict(message="daily comparison passed", core=result["core"],
                                  extensions=counts)), flush=True)
            # No catalogue version changed on December 13. Exercise the latest actual update.
            prior = date(2026, 12, 10)
            catalogue = Path(tmp)/"prior"
            update = build(db, lake, prior, catalogue, tables={"catalogue"})
            record, = update["extensions"]["files"]
            if (record["sha256"] != "d829ea5e5ea3369d5c68a273cae6b1d6f72a42663f07b131af19bf58ea898d16"
                    or digest(refs/str(prior)/record["path"]) != record["sha256"]):
                raise ValueError("Catalogue mismatch")
            counts["catalogue"] = record["rows"]
    finally:
        memory = probe.stop()
        print(json.dumps(dict(message="rehearsal resources", **memory)), flush=True)
    print(json.dumps(dict(message="integrated rehearsal verified", day=str(day), core=result["core"],
                          inputs=result["extensions"]["inputs"], extensions=counts,
                          build_s=round(built-start, 2), elapsed_s=round(perf_counter()-start, 2))), flush=True)


if __name__ == "__main__":
    main()
