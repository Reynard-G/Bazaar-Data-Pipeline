"""Frame builders shared by the silver transform tests.

Frame inputs are naive datetimes: conftest pins both the JVM and Python to UTC, so these are
UTC wall times and survive a Spark round trip unchanged. Instants handed to the pipeline
itself, such as a batch's logical timestamp, are timezone-aware, because timestamp_literal
refuses naive ones.
"""

import gzip
import json
from datetime import datetime

from silver.bronze import QUICK_STATUS

HOUR = datetime(2026, 9, 18, 10, 0, 0)
HOUR_END = datetime(2026, 9, 18, 11, 0, 0)

SNAPSHOT_SCHEMA = (
    "source_timestamp timestamp, product_id string, "
    "sell_offers array<struct<pricePerUnit:double,amount:bigint,orders:int>>, "
    "buy_orders array<struct<pricePerUnit:double,amount:bigint,orders:int>>, "
    f"quick_status {QUICK_STATUS}"
)


def quick(buy: tuple = (0, 0, 0), sell: tuple = (0, 0, 0)) -> dict:
    """A quick_status for snapshots(). Each side is (volume, orders, moving_week) under
    Hypixel's naming, where buy describes the sell offers."""
    status = {}
    for side, (volume, orders, moving_week) in (("buy", buy), ("sell", sell)):
        status |= {
            f"{side}Volume": volume,
            f"{side}Orders": orders,
            f"{side}MovingWeek": moving_week,
        }
    return status


def at(second: int) -> datetime:
    return HOUR.replace(second=second % 60, minute=second // 60)


def t(hour: int, minute: int, second: int) -> datetime:
    return datetime(2026, 9, 18, hour, minute, second)


def level(price: float, amount: int = 10, orders: int = 1) -> tuple:
    return (price, amount, orders)


def snapshots(spark, rows):
    """rows: (source_timestamp, product_id, sell_offers, buy_orders), as staging yields them,
    optionally followed by a quick_status from quick(). A row without one has none."""
    return spark.createDataFrame(
        [row if len(row) == 5 else (*row, None) for row in rows], SNAPSHOT_SCHEMA
    )


def entry(price: float, amount: int = 10, orders: int = 1) -> dict:
    return {"amount": amount, "pricePerUnit": price, "orders": orders}


def bazaar_payload(last_updated_ms: int, **products) -> dict:
    """products: NAME=(buy_summary, sell_summary) in Hypixel's own naming, each level a
    dict from entry()."""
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
    write_bronze(directory, {"success": True, "lastUpdated": last_updated_ms, "items": items})


DOCUMENT_SCHEMA = "source_timestamp timestamp, product_count int"


def documents(spark, rows):
    """rows: (source_timestamp, product_count), the grain read_staged yields per snapshot."""
    return spark.createDataFrame(rows, DOCUMENT_SCHEMA)


# The office holders of 2026-09-28, from the stored payload: mayor (key, name, perks) and
# minister (key, name, perk).
DIAZ = ("economist", "Diaz", ["Volume Trading", "Long Term Investment"])
COLE = ("mining", "Cole", "Mining Fiesta")


def election_payload(
    last_updated_ms: int, mayor: tuple, minister: tuple | None, year: int | None = 515
) -> dict:
    """Shaped like Hypixel's election resource, including the running election, which
    silver does not keep. minister None is a special mayor; year None leaves out
    mayor.election entirely."""
    key, name, perks = mayor
    body = {
        "key": key,
        "name": name,
        "perks": [{"name": perk, "description": f"§7{perk}."} for perk in perks],
    }
    if minister is not None:
        minister_key, minister_name, minister_perk = minister
        body["minister"] = {
            "key": minister_key,
            "name": minister_name,
            "perk": {"name": minister_perk, "description": f"§7{minister_perk}.", "minister": True},
        }
    if year is not None:
        body["election"] = {
            "year": year,
            "candidates": [{"key": key, "name": name, "perks": body["perks"], "votes": 529099}],
        }
    return {
        "success": True,
        "lastUpdated": last_updated_ms,
        "mayor": body,
        "current": {
            "year": (year or 515) + 1,
            "candidates": [{
                "key": "fishing",
                "name": "Marina",
                "perks": [{"name": "Fishing Festival", "description": "", "minister": True}],
                "votes": 1,
            }],
        },
    }


def write_election(directory, doc: dict) -> None:
    """Into an hour directory, as the collector keys the resource: bronze/election/dt=/hr=/."""
    directory.mkdir(parents=True, exist_ok=True)
    write_bronze(directory, doc)
