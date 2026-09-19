"""Partitioned Parquet output for the silver tables."""

from tests.builders import level, snapshots, t

from silver.depth import encode_depth
from silver.quotes import encode_quotes
from silver.write import write_depth, write_partitioned, write_quotes


def test_rewriting_one_hour_leaves_other_partitions_untouched(spark, tmp_path):
    """Reprocessing replaces one partition, never the whole table.

    A plain overwrite would delete every hour already written, so a single corrected hour
    would silently destroy the rest of the day.
    """
    write_depth(encode_depth(snapshots(spark, [
        (t(10, 0, 0), "DIAMOND", [level(100.0)], []),
        (t(11, 0, 0), "DIAMOND", [level(200.0)], []),
    ])), str(tmp_path))

    write_depth(encode_depth(snapshots(spark, [
        (t(10, 0, 0), "DIAMOND", [level(111.0)], []),
    ])), str(tmp_path))

    back = spark.read.parquet(str(tmp_path)).filter("side = 'SELL' AND depth_level = 0")
    assert sorted((str(r.hr), r.price_per_unit) for r in back.collect()) == [
        ("10", 111.0),
        ("11", 200.0),
    ]


def test_quotes_are_partitioned_daily_not_hourly(spark, tmp_path):
    # Quotes are one narrow row per product per snapshot. Hourly partitions would split a
    # day into 24 slices too small to be worth their own metadata.
    write_quotes(encode_quotes(snapshots(spark, [
        (t(10, 0, 0), "DIAMOND", [level(100.0)], []),
        (t(23, 59, 40), "DIAMOND", [level(101.0)], []),
    ])), str(tmp_path))

    back = spark.read.parquet(str(tmp_path))

    assert "hr" not in back.columns
    assert {str(r.dt) for r in back.collect()} == {"2026-09-18"}
    assert sorted(r.best_sell_price for r in back.collect()) == [100.0, 101.0]


def test_a_partition_is_written_as_one_file_not_one_per_shuffle_task(spark, tmp_path):
    # Unioned frames carry their shuffle partitions into the write. Before this, the
    # exceptions table wrote 361 files for 1,509 rows, about four rows each.
    left = spark.createDataFrame([("A", "2026-09-18")], "product_id string, dt string").distinct()
    right = spark.createDataFrame([("B", "2026-09-18")], "product_id string, dt string").distinct()

    write_partitioned(left.unionByName(right), str(tmp_path), ["dt"], sort_by=["product_id"])

    assert len(list(tmp_path.glob("dt=*/*.parquet"))) == 1
