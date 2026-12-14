"""Exercise the daily publisher in an execution-specific, non-serving prefix."""

from datetime import date
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace

import google.auth
from google.auth.transport.requests import AuthorizedSession
from google.cloud import storage

from silver.daily import BUCKET, PROJECT, PREFIX, fetch_observations, prepare, publish
from silver.integrated_rehearsal import compare
from silver.job import connect
from silver.memory import MemoryProbe


class Interrupted(Exception):
    pass


class Sandbox:
    """Translate every bucket operation, including preflight listings."""

    def __init__(self, bucket, execution):
        if not re.fullmatch(r"bazaar-publish-[a-z0-9-]+", execution):
            raise ValueError("Expected a rehearsal execution name")
        self.bucket = bucket
        self.prefix = f"silver/_rehearsals/{execution}/"
        self.stop_at = None

    def blob(self, name):
        if name == self.stop_at:
            raise Interrupted(name)
        return self.bucket.blob(self.prefix + name)

    def get_blob(self, name):
        return self.bucket.get_blob(self.prefix + name)

    def list_blobs(self, prefix):
        for blob in self.bucket.list_blobs(prefix=self.prefix + prefix):
            yield SimpleNamespace(name=blob.name.removeprefix(self.prefix), generation=blob.generation)

    def generations(self):
        return {b.name: b.generation for b in self.list_blobs("")}


def exercise(area, day, stage):
    if area.generations():
        raise ValueError("Rehearsal destination already exists")
    marker = f"silver/publications/{day}.json"
    manifest = f"{PREFIX}/days/{day}/manifest.json"
    area.stop_at = manifest
    try:
        publish(area, day, stage)
    except Interrupted:
        area.stop_at = None
    else:
        raise RuntimeError("Expected a controlled interruption")
    before = area.generations()
    if manifest in before or json.loads(area.get_blob(marker).download_as_bytes())["status"] != "publishing":
        raise ValueError("Incomplete release exposed")
    print(json.dumps(dict(message="interruption verified", objects=len(before))), flush=True)
    publish(area, day, stage)
    after = area.generations()
    if (set(after) != set(before) | {manifest} or after[marker] == before[marker]
            or any(after[k] != v for k, v in before.items() if k != marker)
            or json.loads(area.get_blob(marker).download_as_bytes())["status"] != "complete"):
        raise ValueError("Recovery changed existing data or failed to complete")
    publish(area, day, stage)
    if area.generations() != after:
        raise ValueError("Replay changed published objects")
    return dict(resumed=True, unchanged=True, objects=len(after))


def main():
    day = date(2026, 12, 13)
    lake = Path("/lake")
    area = Sandbox(storage.Client(project=PROJECT).bucket(BUCKET), os.environ["CLOUD_RUN_EXECUTION"])
    start = monotonic()
    probe = MemoryProbe()
    probe.start()
    try:
        with TemporaryDirectory(dir="/tmp") as tmp, connect() as db:
            seen = Path(tmp)/"seen.csv"
            credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/bigquery"])
            with AuthorizedSession(credentials) as session:
                expected = fetch_observations(session, day, seen)
            print(json.dumps(dict(message="live lookup passed", inputs=len(expected))), flush=True)
            stage = Path(tmp)/"stage"
            result = prepare(db, lake, day, stage, seen, expected)
            counts = compare(lake, day, stage, result)
            built = monotonic()
            verified = exercise(area, day, stage)
    finally:
        memory = probe.stop()
    print(json.dumps(dict(message="publication rehearsal verified", core=result["core"],
                          extensions=counts, prefix=area.prefix, build_s=round(built-start, 2),
                          elapsed_s=round(monotonic()-start, 2), **verified, **memory)), flush=True)


if __name__ == "__main__":
    main()
