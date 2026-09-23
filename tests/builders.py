"""Frame builders shared by the silver transform tests.

Frame inputs are naive datetimes: conftest pins both the JVM and Python to UTC, so these are
UTC wall times and survive a Spark round trip unchanged. Instants handed to the pipeline
itself, such as a batch's logical timestamp, are timezone-aware, because timestamp_literal
refuses naive ones.
"""

import gzip
import json
from datetime import datetime, timezone

from silver.bronze import QUICK_STATUS

HOUR = datetime(2026, 9, 18, 10, 0, 0)
HOUR_END = datetime(2026, 9, 18, 11, 0, 0)

SNAPSHOT_SCHEMA = (
    "source_timestamp timestamp, product_id string, "
    "buy_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>, "
    "sell_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>, "
    f"quick_status {QUICK_STATUS}"
)


def read_back(moment: datetime) -> datetime:
    """An aware instant as Spark returns it: naive, in the process zone, which is UTC here."""
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def at(second: int) -> datetime:
    return HOUR.replace(second=second % 60, minute=second // 60)


def t(hour: int, minute: int, second: int) -> datetime:
    return datetime(2026, 9, 18, hour, minute, second)


def level(price: float, amount: int = 10, orders: int = 1) -> tuple:
    return (price, amount, orders)


def quick(buy: tuple = (0.0, 0, 0, 0), sell: tuple = (0.0, 0, 0, 0)) -> dict:
    """A quick_status. Each side is (price, volume, orders, moving_week), under Hypixel's
    naming: buy is the buy_summary side, which holds sell offers."""
    status = {}
    for side, (price, volume, orders, moving_week) in (("buy", buy), ("sell", sell)):
        status |= {
            f"{side}Price": price,
            f"{side}Volume": volume,
            f"{side}Orders": orders,
            f"{side}MovingWeek": moving_week,
        }
    return status


def snapshots(spark, rows):
    """rows: (source_timestamp, product_id, buy_levels, sell_levels), optionally followed by
    a quick_status from quick(). A row without one has none."""
    return spark.createDataFrame(
        [row if len(row) == 5 else (*row, None) for row in rows], SNAPSHOT_SCHEMA
    )


def entry(price: float, amount: int = 10, orders: int = 1) -> dict:
    return {"amount": amount, "pricePerUnit": price, "orders": orders}


def quick_status_of(name: str, buy: list[dict], sell: list[dict]) -> dict:
    """Shaped like Hypixel's, including a price of 0.0 for a side with no orders. The price
    is the top level here for simplicity; the real one is a top-2% weighted average."""
    status = {"productId": name}
    for side, levels in (("buy", buy), ("sell", sell)):
        status |= {
            f"{side}Price": levels[0]["pricePerUnit"] if levels else 0.0,
            f"{side}Volume": sum(level["amount"] for level in levels),
            f"{side}Orders": sum(level["orders"] for level in levels),
            f"{side}MovingWeek": 350_000 if levels else 0,
        }
    return status


def bazaar_payload(last_updated_ms: int, **products) -> dict:
    """products: NAME=(buy_levels, sell_levels), each level a dict from entry()."""
    return {
        "success": True,
        "lastUpdated": last_updated_ms,
        "products": {
            name: {
                "product_id": name,
                "buy_summary": buy,
                "sell_summary": sell,
                "quick_status": quick_status_of(name, buy, sell),
            }
            for name, (buy, sell) in products.items()
        },
    }


def write_bronze(directory, doc: dict) -> None:
    """Mirrors the collector's key format: gzipped exact bytes, named by lastUpdated."""
    target = directory / f"{doc['lastUpdated']}.json.gz"
    target.write_bytes(gzip.compress(json.dumps(doc).encode(), mtime=0))


def write_items(directory, items: list[dict], last_updated_ms: int) -> None:
    doc = {"success": True, "lastUpdated": last_updated_ms, "items": items}
    (directory / f"{last_updated_ms}.json.gz").write_bytes(
        gzip.compress(json.dumps(doc).encode(), mtime=0)
    )


DOCUMENT_SCHEMA = "source_timestamp timestamp, product_count int"


def documents(spark, rows):
    """rows: (source_timestamp, product_count), the grain read_bronze yields per snapshot."""
    return spark.createDataFrame(rows, DOCUMENT_SCHEMA)
