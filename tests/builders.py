"""Frame builders shared by the silver transform tests.

Naive datetimes throughout: conftest pins both the JVM and Python to UTC, so these are UTC
wall times and survive a Spark round trip unchanged.
"""

from datetime import datetime

HOUR = datetime(2026, 9, 18, 10, 0, 0)
HOUR_END = datetime(2026, 9, 18, 11, 0, 0)

SNAPSHOT_SCHEMA = (
    "source_timestamp timestamp, product_id string, "
    "buy_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>, "
    "sell_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>"
)


def at(second: int) -> datetime:
    return HOUR.replace(second=second % 60, minute=second // 60)


def t(hour: int, minute: int, second: int) -> datetime:
    return datetime(2026, 9, 18, hour, minute, second)


def level(price: float, amount: int = 10, orders: int = 1) -> tuple:
    return (price, amount, orders)


def snapshots(spark, rows):
    """rows: (source_timestamp, product_id, buy_levels, sell_levels)."""
    return spark.createDataFrame(rows, SNAPSHOT_SCHEMA)
