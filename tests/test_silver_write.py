"""Partitioned Parquet output for the silver tables."""

from datetime import date, datetime, timezone

from tests.builders import collect, level, snapshots, t

from silver.quotes import encode_quotes
from silver.write import write_quotes

DAY = date(2026, 9, 18)


def read_back(con, path):
    return collect(con.sql(f"SELECT * FROM read_parquet('{path}/**/*.parquet', hive_partitioning = true)"))


def test_rewriting_one_day_leaves_other_partitions_untouched(con, tmp_path):
    """Reprocessing replaces one partition, never the whole table.

    A plain overwrite would delete every day already written, so a single corrected day
    would silently destroy the rest of the table.
    """
    next_day = datetime(2026, 9, 19, 10, 0, 0, tzinfo=timezone.utc)
    write_quotes(encode_quotes(snapshots(con, [
        (t(10, 0, 0), "DIAMOND", [level(100.0)], []),
        (next_day, "DIAMOND", [level(200.0)], []),
    ])), str(tmp_path), DAY)

    write_quotes(encode_quotes(snapshots(con, [
        (t(10, 0, 0), "DIAMOND", [level(111.0)], []),
    ])), str(tmp_path), DAY)

    assert sorted((str(r.dt), r.best_sell_price) for r in read_back(con, tmp_path)) == [
        ("2026-09-18", 111.0),
        ("2026-09-19", 200.0),
    ]


def test_quotes_are_partitioned_daily_not_hourly(con, tmp_path):
    # Quotes are one narrow row per product per snapshot. Hourly partitions would split a
    # day into 24 slices too small to be worth their own metadata.
    write_quotes(encode_quotes(snapshots(con, [
        (t(10, 0, 0), "DIAMOND", [level(100.0)], []),
        (t(23, 59, 40), "DIAMOND", [level(101.0)], []),
    ])), str(tmp_path), DAY)

    rows = read_back(con, tmp_path)

    assert [path.name for path in tmp_path.iterdir()] == ["dt=2026-09-18"]
    assert sorted(r.best_sell_price for r in rows) == [100.0, 101.0]


def test_a_quote_is_partitioned_by_its_utc_day(con, tmp_path):
    # 02:00 UTC on the 19th is the evening of the 18th in Chicago, where the session runs.
    write_quotes(encode_quotes(snapshots(con, [
        (datetime(2026, 9, 19, 2, 0, 0, tzinfo=timezone.utc), "DIAMOND", [level(100.0)], []),
    ])), str(tmp_path), date(2026, 9, 19))

    assert [path.name for path in tmp_path.iterdir()] == ["dt=2026-09-19"]


def test_a_rewritten_partition_is_one_file_even_where_an_earlier_writer_left_several(con, tmp_path):
    # Spark wrote a partition as several part files. Replacing only one of them, or adding a
    # file beside them, would double-count every row those files still hold.
    write_quotes(encode_quotes(snapshots(con, [(t(10, 0, 0), "DIAMOND", [level(100.0)], [])])), str(tmp_path), DAY)
    partition = tmp_path / "dt=2026-09-18"
    (written,) = partition.glob("*.parquet")
    for name in ("part-00000-a.c000.zstd.parquet", "part-00001-b.c000.zstd.parquet"):
        (partition / name).write_bytes(written.read_bytes())

    write_quotes(encode_quotes(snapshots(con, [(t(10, 0, 0), "DIAMOND", [level(111.0)], [])])), str(tmp_path), DAY)

    assert len(list(partition.glob("*.parquet"))) == 1
    assert [r.best_sell_price for r in read_back(con, tmp_path)] == [111.0]


def test_rows_are_written_in_one_order_whatever_order_they_arrive_in(con, tmp_path):
    # A rebuild must reproduce the file, not merely its rows, so the write sorts fully.
    rows = [
        (t(10, 0, 20), "EMERALD", [level(5.0)], []),
        (t(10, 0, 0), "DIAMOND", [level(100.0)], []),
        (t(10, 0, 0), "EMERALD", [level(4.0)], []),
    ]
    write_quotes(encode_quotes(snapshots(con, rows)), str(tmp_path / "first"), DAY)
    write_quotes(encode_quotes(snapshots(con, list(reversed(rows)))), str(tmp_path / "second"), DAY)

    first = (tmp_path / "first" / "dt=2026-09-18").glob("*.parquet")
    second = (tmp_path / "second" / "dt=2026-09-18").glob("*.parquet")
    assert [path.read_bytes() for path in first] == [path.read_bytes() for path in second]
