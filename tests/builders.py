"""Relation builders shared by the silver transform tests.

Instants are timezone-aware UTC. The test session runs off UTC (conftest), so a naive value
would be read as the session's wall time and land hours away from the instant meant.
"""

import gzip
import itertools
import json
from collections import namedtuple
from datetime import datetime, timezone

from silver.bronze import LEVELS, QUICK_STATUS

HOUR = datetime(2026, 9, 18, 10, 0, 0, tzinfo=timezone.utc)
HOUR_END = datetime(2026, 9, 18, 11, 0, 0, tzinfo=timezone.utc)

_table_numbers = itertools.count()


def collect(relation) -> list:
    """Every row as an object with one attribute per column, as the tests read them."""
    row = namedtuple("Row", relation.columns)
    return [row(*values) for values in relation.fetchall()]


def count(relation) -> int:
    return relation.aggregate("count(*)").fetchone()[0]


def _table(con, columns: str, rows: list) -> object:
    name = f"built_{next(_table_numbers)}"
    con.execute(f"CREATE TEMP TABLE {name} ({columns})")
    if rows:
        placeholders = ", ".join("?" for _ in rows[0])
        con.executemany(f"INSERT INTO {name} VALUES ({placeholders})", rows)
    return con.table(name)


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
    return datetime(2026, 9, 18, hour, minute, second, tzinfo=timezone.utc)


def level(price: float, amount: int = 10, orders: int = 1) -> tuple:
    return (price, amount, orders)


def _book(levels: list | None) -> list[dict] | None:
    if levels is None:
        return None
    return [{"pricePerUnit": price, "amount": amount, "orders": orders} for price, amount, orders in levels]


def snapshots(con, rows):
    """rows: (source_timestamp, product_id, sell_offers, buy_orders), as staging names the
    sides, optionally followed by a quick_status from quick(). A row without one has none."""
    return _table(
        con,
        "source_timestamp TIMESTAMPTZ, product_id VARCHAR, "
        f"sell_offers {LEVELS}, buy_orders {LEVELS}, quick_status {QUICK_STATUS}",
        [
            (moment, product, _book(sell), _book(buy), status[0] if status else None)
            for moment, product, sell, buy, *status in rows
        ],
    )


def documents(con, rows):
    """rows: (source_timestamp, product_count), the grain stage_bronze yields per snapshot."""
    return _table(con, "source_timestamp TIMESTAMPTZ, product_count BIGINT", rows)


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
