"""Container memory read from inside the container, where every byte is visible.

Cloud Run's memory metric has a 60 s sample period and this job's peak lasts about two
minutes, so identical builds of one day reported anything from 0.53 to 0.86 of the limit.
The cgroup's own counters record the true peak, and memory.stat splits it into program
memory (anon) and cached files (file), of which shmem is the part backed by memory: on
Cloud Run that includes whatever DuckDB spills to its temp directory under /tmp.
"""

from __future__ import annotations

import os
import threading

GIB = 2**30

_V2 = {"usage": "memory.current", "peak": "memory.peak", "limit": "memory.max", "stat": "memory.stat"}
_V1 = {
    "usage": "memory/memory.usage_in_bytes",
    "peak": "memory/memory.max_usage_in_bytes",
    "limit": "memory/memory.limit_in_bytes",
    "stat": "memory/memory.stat",
}
# memory.stat names the same quantities differently in the two cgroup versions.
_STAT_NAMES = {"anon": ("anon", "rss"), "file": ("file", "cache"), "shmem": ("shmem",)}


def _read_int(path: str) -> int | None:
    """A counter's value, or None where the file is absent or reads "max" (no limit)."""
    try:
        with open(path) as handle:
            text = handle.read().strip()
        return None if text == "max" else int(text)
    except (OSError, ValueError):
        return None


def _read_stat(path: str) -> dict[str, int]:
    try:
        with open(path) as handle:
            pairs = (line.split() for line in handle)
            return {name: int(value) for name, value in pairs}
    except (OSError, ValueError):
        return {}


def directory_bytes(path: str) -> int:
    """Bytes in every file under path. DuckDB creates and deletes spill files while this
    walks, so a file that vanishes between listing and measuring counts as nothing."""
    total = 0
    for directory, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(directory, name)).st_size
            except OSError:
                pass
    return total


def _gib(value: int | None) -> float | None:
    return None if value is None else round(value / GIB, 2)


def _own_v2_cgroup(cgroup_root: str, proc_cgroup: str) -> str | None:
    """The process's own cgroup directory, from the unified "0::/path" line.

    Inside a cgroup namespace /sys/fs/cgroup already is the process's cgroup; outside one it
    is the host's root, which carries no memory.current.
    """
    try:
        with open(proc_cgroup) as handle:
            for line in handle:
                if line.startswith("0::"):
                    return os.path.join(cgroup_root, line.strip()[3:].lstrip("/"))
    except OSError:
        pass
    return None


def _find_layout(cgroup_root: str, proc_cgroup: str) -> tuple[str, dict[str, str]] | tuple[None, None]:
    candidates = [(cgroup_root, _V2), (cgroup_root, _V1)]
    own = _own_v2_cgroup(cgroup_root, proc_cgroup)
    if own is not None:
        candidates.append((own, _V2))
    for root, layout in candidates:
        if os.path.exists(os.path.join(root, layout["usage"])):
            return root, layout
    return None, None


class MemoryProbe:
    """Samples the container's memory on a background thread until stopped."""

    def __init__(
        self,
        cgroup_root: str = "/sys/fs/cgroup",
        scratch_dir: str = "/tmp",
        interval_seconds: float = 1.0,
        proc_cgroup: str = "/proc/self/cgroup",
    ):
        self._scratch_dir = scratch_dir
        self._interval = interval_seconds
        root, self._layout = _find_layout(cgroup_root, proc_cgroup)
        self._paths = {key: os.path.join(root, relative) for key, relative in (self._layout or {}).items()}
        self._sampled_peak: int | None = None
        self._at_peak: dict[str, int | None] = {"anon": None, "file": None, "shmem": None}
        self.scratch_peak_bytes = 0
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def sample(self) -> None:
        self.scratch_peak_bytes = max(self.scratch_peak_bytes, directory_bytes(self._scratch_dir))
        if self._layout is None:
            return
        usage = _read_int(self._paths["usage"])
        if usage is None or (self._sampled_peak is not None and usage <= self._sampled_peak):
            return
        self._sampled_peak = usage
        stat = _read_stat(self._paths["stat"])
        self._at_peak = {
            part: next((stat[name] for name in names if name in stat), None) for part, names in _STAT_NAMES.items()
        }

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="memory-probe", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stopped.wait(self._interval):
            self.sample()

    def stop(self) -> dict:
        self._stopped.set()
        if self._thread is not None:
            self._thread.join()
        self.sample()
        return self.summary()

    def summary(self) -> dict:
        kernel_peak = _read_int(self._paths["peak"]) if self._layout else None
        peak = kernel_peak if kernel_peak is not None else self._sampled_peak
        source = "kernel" if kernel_peak is not None else "sampled" if peak is not None else None
        return {
            "memory_peak_gib": _gib(peak),
            "memory_peak_source": source,
            "memory_sampled_peak_gib": _gib(self._sampled_peak),
            "memory_limit_gib": _gib(_read_int(self._paths["limit"])) if self._layout else None,
            "anon_at_peak_gib": _gib(self._at_peak["anon"]),
            "file_at_peak_gib": _gib(self._at_peak["file"]),
            "shmem_at_peak_gib": _gib(self._at_peak["shmem"]),
            "scratch_peak_gib": _gib(self.scratch_peak_bytes),
        }
