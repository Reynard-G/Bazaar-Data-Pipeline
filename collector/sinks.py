"""Where bytes land. Every write is create-if-absent: nothing is ever overwritten."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Protocol


class Sink(Protocol):
    def write_if_absent(self, key: str, data: bytes, content_type: str) -> bool:
        """Store data at key unless an object already exists there.

        Returns True if this call created the object, False if it already existed.
        """
        ...


class LocalSink:
    """Filesystem sink for development and tests. Mirrors the bucket layout under root."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def write_if_absent(self, key: str, data: bytes, content_type: str) -> bool:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        try:
            # Hard-linking is atomic and fails if the target exists, so a crash
            # can never leave a half-written file at the final path.
            os.link(tmp, path)
        except FileExistsError:
            return False
        finally:
            tmp.unlink(missing_ok=True)
        return True


class GcsSink:
    """Google Cloud Storage sink.

    The runtime identity only needs roles/storage.objectCreator on the bucket. That role
    cannot overwrite or delete, so raw data is append-only by permission, not just by
    convention.
    """

    def __init__(self, bucket: str, client: object | None = None) -> None:
        from google.cloud import storage  # lazy import: tests and local runs don't need it

        self._bucket = (client or storage.Client()).bucket(bucket)

    def write_if_absent(self, key: str, data: bytes, content_type: str) -> bool:
        from google.api_core.exceptions import PreconditionFailed

        blob = self._bucket.blob(key)
        try:
            # if_generation_match=0 means "only if no live object has this name", which is
            # atomic and needs no prior existence check. Probed against a scratch bucket:
            # with objectCreator alone GCS still answers 412 here, while blob.exists() would
            # answer 403, so the precondition is what lets this identity stay write-only.
            # It also makes the client library's automatic upload retries safe, since a retry
            # can never overwrite. One quirk: if a successful write's response is lost, the
            # retry gets a 412 and this run reports "duplicate" even though it stored the
            # object. The data is still correct.
            blob.upload_from_string(data, content_type=content_type, if_generation_match=0)
        except PreconditionFailed:
            return False
        return True
