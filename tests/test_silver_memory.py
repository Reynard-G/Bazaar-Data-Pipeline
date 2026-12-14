"""Container memory read from the kernel's own counters.

Cloud Run's memory metric samples once a minute and this job's peak lasts about two
minutes, so identical builds reported anything from 0.53 to 0.86 of the limit. These tests
build fake cgroup directories in both layouts rather than read the host's.
"""

from silver.memory import GIB, MemoryProbe, directory_bytes


def write_v2(root, current, peak=None, limit="max", anon=0, file=0, shmem=0):
    root.mkdir(parents=True, exist_ok=True)
    if peak is not None:
        (root / "memory.peak").write_text(f"{peak}\n")
    (root / "memory.max").write_text(f"{limit}\n")
    (root / "memory.stat").write_text(f"anon {anon}\nfile {file}\nkernel 4096\nshmem {shmem}\n")
    # Expose the new peak only once the background probe can read its breakdown.
    (root / "memory.current").write_text(f"{current}\n")


def write_v1(root, usage, max_usage, limit, rss=0, cache=0, shmem=0):
    memory = root / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "memory.usage_in_bytes").write_text(f"{usage}\n")
    (memory / "memory.max_usage_in_bytes").write_text(f"{max_usage}\n")
    (memory / "memory.limit_in_bytes").write_text(f"{limit}\n")
    (memory / "memory.stat").write_text(f"cache {cache}\nrss {rss}\nshmem {shmem}\nmapped_file 0\n")


def probe_of(tmp_path, **kwargs):
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    return MemoryProbe(
        cgroup_root=str(tmp_path / "cgroup"),
        scratch_dir=str(scratch),
        proc_cgroup=str(tmp_path / "no_proc_cgroup"),
        **kwargs,
    )


def test_the_process_own_cgroup_is_found_when_the_root_has_no_counters(tmp_path):
    # Outside a cgroup namespace, /sys/fs/cgroup is the host's root, which carries no
    # memory.current; the counters are in the cgroup /proc/self/cgroup names.
    write_v2(tmp_path / "cgroup" / "user.slice" / "session-1.scope", current=3 * GIB, peak=4 * GIB)
    (tmp_path / "proc_cgroup").write_text("0::/user.slice/session-1.scope\n")
    probe = MemoryProbe(
        cgroup_root=str(tmp_path / "cgroup"),
        scratch_dir=str(tmp_path),
        proc_cgroup=str(tmp_path / "proc_cgroup"),
    )

    probe.sample()

    assert probe.summary()["memory_peak_gib"] == 4.0


def test_v2_reports_the_kernel_peak_and_the_breakdown_at_the_highest_sample(tmp_path):
    write_v2(tmp_path / "cgroup", current=12 * GIB, peak=14 * GIB, limit=16 * GIB,
             anon=8 * GIB, file=4 * GIB, shmem=3 * GIB)
    probe = probe_of(tmp_path)

    probe.sample()
    summary = probe.summary()

    assert summary["memory_limit_gib"] == 16.0
    assert summary["memory_peak_gib"] == 14.0
    assert summary["memory_peak_source"] == "kernel"
    assert summary["memory_sampled_peak_gib"] == 12.0
    assert (summary["anon_at_peak_gib"], summary["file_at_peak_gib"], summary["shmem_at_peak_gib"]) == (8.0, 4.0, 3.0)


def test_the_v1_layout_is_read_when_v2_is_absent(tmp_path):
    write_v1(tmp_path / "cgroup", usage=6 * GIB, max_usage=7 * GIB, limit=16 * GIB,
             rss=4 * GIB, cache=2 * GIB, shmem=GIB)
    probe = probe_of(tmp_path)

    probe.sample()
    summary = probe.summary()

    assert summary["memory_peak_gib"] == 7.0
    assert summary["memory_peak_source"] == "kernel"
    assert summary["memory_limit_gib"] == 16.0
    assert (summary["anon_at_peak_gib"], summary["file_at_peak_gib"], summary["shmem_at_peak_gib"]) == (4.0, 2.0, 1.0)


def test_an_unlimited_cgroup_reports_no_limit_rather_than_a_number(tmp_path):
    write_v2(tmp_path / "cgroup", current=GIB, peak=GIB, limit="max")
    probe = probe_of(tmp_path)

    probe.sample()

    assert probe.summary()["memory_limit_gib"] is None


def test_without_a_kernel_peak_the_highest_sample_stands_in(tmp_path):
    # memory.peak arrived in Linux 5.19; an older kernel has only the current figure.
    write_v2(tmp_path / "cgroup", current=5 * GIB, peak=None)
    probe = probe_of(tmp_path)

    probe.sample()
    summary = probe.summary()

    assert summary["memory_peak_gib"] == 5.0
    assert summary["memory_peak_source"] == "sampled"


def test_without_cgroup_files_every_figure_is_null_and_nothing_raises(tmp_path):
    probe = probe_of(tmp_path)

    probe.sample()
    summary = probe.summary()

    assert summary["memory_peak_gib"] is None
    assert summary["memory_peak_source"] is None
    assert summary["anon_at_peak_gib"] is None
    assert summary["scratch_peak_gib"] == 0.0


def test_the_breakdown_comes_from_the_highest_sample_not_the_last(tmp_path):
    cgroup = tmp_path / "cgroup"
    write_v2(cgroup, current=10 * GIB, anon=6 * GIB, file=4 * GIB, shmem=4 * GIB)
    probe = probe_of(tmp_path)
    probe.sample()
    write_v2(cgroup, current=3 * GIB, anon=3 * GIB, file=0, shmem=0)
    probe.sample()

    summary = probe.summary()

    assert summary["memory_sampled_peak_gib"] == 10.0
    assert summary["shmem_at_peak_gib"] == 4.0


def test_scratch_usage_is_the_largest_total_seen_under_the_directory(tmp_path):
    probe = probe_of(tmp_path)
    shuffle = tmp_path / "scratch" / "blockmgr-1" / "0a"
    shuffle.mkdir(parents=True)
    (shuffle / "shuffle_0_0_0.data").write_bytes(b"x" * 3000)
    (tmp_path / "scratch" / "spark-2.txt").write_bytes(b"x" * 1000)
    probe.sample()
    (shuffle / "shuffle_0_0_0.data").unlink()
    probe.sample()

    assert probe.scratch_peak_bytes == 4000
    assert directory_bytes(str(tmp_path / "scratch")) == 1000


def test_a_started_probe_keeps_sampling_until_stopped(tmp_path):
    cgroup = tmp_path / "cgroup"
    write_v2(cgroup, current=2 * GIB)
    probe = probe_of(tmp_path, interval_seconds=0.01)

    probe.start()
    write_v2(cgroup, current=9 * GIB, anon=9 * GIB)
    summary = probe.stop()

    assert summary["memory_sampled_peak_gib"] == 9.0
    assert summary["anon_at_peak_gib"] == 9.0
