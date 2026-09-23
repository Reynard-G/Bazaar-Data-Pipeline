"""Frame builders shared by the silver transform tests.

Frame inputs are naive datetimes: conftest pins both the JVM and Python to UTC, so these are
UTC wall times and survive a Spark round trip unchanged. Instants handed to the pipeline
itself, such as a batch's logical timestamp, are timezone-aware, because timestamp_literal
refuses naive ones.
"""

import gzip
import json
from datetime import datetime, timezone

HOUR = datetime(2026, 9, 18, 10, 0, 0)
HOUR_END = datetime(2026, 9, 18, 11, 0, 0)

SNAPSHOT_SCHEMA = (
    "source_timestamp timestamp, product_id string, "
    "buy_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>, "
    "sell_summary array<struct<pricePerUnit:double,amount:bigint,orders:int>>"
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


def snapshots(spark, rows):
    """rows: (source_timestamp, product_id, buy_levels, sell_levels)."""
    return spark.createDataFrame(rows, SNAPSHOT_SCHEMA)


def entry(price: float, amount: int = 10, orders: int = 1) -> dict:
    return {"amount": amount, "pricePerUnit": price, "orders": orders}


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
                "quick_status": {"productId": name, "buyPrice": 0.0, "sellPrice": 0.0},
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
