"""Hypixel's source semantics, checked against the pipeline from a raw payload.

Everything past staging reads sell_offers and buy_orders, so these are the only tests that
start from Hypixel's own field names. A summary is named for what a taker can do, not for
the orders resting in it: buy_summary lists the sell offers an instant buy fills from, and
sell_summary the buy orders an instant sell fills.
"""

from datetime import datetime

import pytest

from tests.builders import entry, write_bronze, write_election

from silver.bronze import read_staged, stage_bronze
from silver.election import read_election
from silver.depth import encode_depth
from silver.quotes import encode_quotes

PAYLOAD = {
    "success": True,
    "lastUpdated": 1789696921012,
    "products": {
        "ENCHANTED_DIAMOND": {
            "product_id": "ENCHANTED_DIAMOND",
            "buy_summary": [entry(1402.0, amount=128, orders=1), entry(1405.0, amount=64, orders=2)],
            "sell_summary": [entry(1310.5, amount=512, orders=3), entry(1300.0, amount=100, orders=2)],
            "quick_status": {"productId": "ENCHANTED_DIAMOND", "buyPrice": 1405.9, "sellPrice": 1308.1},
        },
        "OBSCURE_TROPHY_FISH": {
            "product_id": "OBSCURE_TROPHY_FISH",
            "buy_summary": [],
            "sell_summary": [],
            "quick_status": {"productId": "OBSCURE_TROPHY_FISH", "buyPrice": 0.0, "sellPrice": 0.0},
        },
        "REVERSED": {
            "product_id": "REVERSED",
            "buy_summary": [entry(16000.0), entry(15000.0)],
            "sell_summary": [entry(13000.0), entry(14000.0)],
            "quick_status": {"productId": "REVERSED", "buyPrice": 15500.0, "sellPrice": 13500.0},
        },
    },
}


@pytest.fixture(scope="module")
def staged(spark, tmp_path_factory):
    root = tmp_path_factory.mktemp("contracts")
    bronze = root / "bronze"
    bronze.mkdir()
    write_bronze(bronze, PAYLOAD)
    stage_bronze(spark, str(bronze), str(root / "staging"))
    return read_staged(spark, str(root / "staging")).snapshots


@pytest.fixture(scope="module")
def quotes(staged):
    return {row.product_id: row for row in encode_quotes(staged).collect()}


def test_buy_summary_holds_the_sell_offers_and_sell_summary_the_buy_orders(quotes):
    diamond = quotes["ENCHANTED_DIAMOND"]

    assert (diamond.best_sell_price, diamond.best_sell_amount, diamond.best_sell_orders) == (1402.0, 128, 1)
    assert (diamond.best_buy_price, diamond.best_buy_amount, diamond.best_buy_orders) == (1310.5, 512, 3)


def test_depth_labels_each_summary_by_the_side_it_holds(staged):
    tops = encode_depth(staged).filter("product_id = 'ENCHANTED_DIAMOND' AND depth_level = 0")

    assert {row.side: row.price_per_unit for row in tops.collect()} == {"SELL": 1402.0, "BUY": 1310.5}


def test_the_spread_comes_from_the_summaries_not_quick_status(quotes):
    # quick_status buyPrice and sellPrice are volume-weighted averages of the top 2% of
    # orders, not top of book. This payload's would give a spread of 97.8.
    assert quotes["ENCHANTED_DIAMOND"].spread_raw == 91.5


def test_an_empty_summary_gives_null_prices_never_zero(quotes):
    # quick_status reports 0.0 for an empty side. Carried through, a zero buy price reads as
    # a free item and an infinite margin.
    fish = quotes["OBSCURE_TROPHY_FISH"]

    assert (fish.best_sell_price, fish.best_buy_price, fish.spread_raw) == (None, None, None)
    assert fish.is_crossed is False


def test_sell_offers_ascend_and_buy_orders_descend(quotes):
    diamond, reversed_book = quotes["ENCHANTED_DIAMOND"], quotes["REVERSED"]

    assert (diamond.sell_levels_unordered_at, diamond.buy_levels_unordered_at) == (None, None)
    assert (reversed_book.sell_levels_unordered_at, reversed_book.buy_levels_unordered_at) == (1, 1)


# Two consecutive bronze snapshots, 2026-09-21 12:00:01 and 12:00:21 UTC, trimmed to three
# levels a side. Between them 19 ENCHANTED_SUGAR_CANE were bought instantly from the best
# sell offer and 82 TITANIUM_ORE sold instantly into the best buy order; nothing else on
# either book moved. Measured over the hour: rises in buyMovingWeek matched the sell-offer
# side 1,293 times against 60 for the other side (design doc ADR-023).
TRADED_MS = (1789992001039, 1789992021016)
SUGAR_CANE = [
    {
        "buy_summary": [entry(102000.0, 63, 1), entry(102471.5, 1674, 2), entry(102471.8, 9, 1)],
        "sell_summary": [entry(99800.6, 410, 1), entry(99800.5, 218, 1), entry(99800.4, 196, 1)],
        "quick_status": {
            "sellPrice": 99800.5652866242, "sellVolume": 30694, "sellMovingWeek": 580835,
            "sellOrders": 20, "buyPrice": 102440.29779411765, "buyVolume": 46329,
            "buyMovingWeek": 908968, "buyOrders": 69,
        },
    },
    {
        "buy_summary": [entry(102000.0, 44, 1), entry(102471.5, 1674, 2), entry(102471.8, 9, 1)],
        "sell_summary": [entry(99800.6, 410, 1), entry(99800.5, 218, 1), entry(99800.4, 196, 1)],
        "quick_status": {
            "sellPrice": 99800.5652866242, "sellVolume": 30694, "sellMovingWeek": 580835,
            "sellOrders": 20, "buyPrice": 102449.26420150054, "buyVolume": 46310,
            "buyMovingWeek": 908987, "buyOrders": 69,
        },
    },
]
TITANIUM = [
    {
        "buy_summary": [entry(150.5, 88, 1), entry(150.7, 1722, 2), entry(150.8, 90, 1)],
        "sell_summary": [entry(134.8, 71312, 1), entry(134.7, 49492, 1), entry(134.5, 17407, 1)],
        "quick_status": {
            "sellPrice": 133.90379784153495, "sellVolume": 19336584, "sellMovingWeek": 87979050,
            "sellOrders": 329, "buyPrice": 152.8555556812696, "buyVolume": 12502699,
            "buyMovingWeek": 529114, "buyOrders": 372,
        },
    },
    {
        "buy_summary": [entry(150.5, 88, 1), entry(150.7, 1722, 2), entry(150.8, 90, 1)],
        "sell_summary": [entry(134.8, 71230, 1), entry(134.7, 49492, 1), entry(134.5, 17407, 1)],
        "quick_status": {
            "sellPrice": 133.90363732865043, "sellVolume": 19336502, "sellMovingWeek": 87979132,
            "sellOrders": 329, "buyPrice": 152.8555556812696, "buyVolume": 12502699,
            "buyMovingWeek": 529114, "buyOrders": 372,
        },
    },
]


@pytest.fixture(scope="module")
def traded(spark, tmp_path_factory):
    """Quotes per product, oldest snapshot first."""
    root = tmp_path_factory.mktemp("traded")
    bronze = root / "bronze"
    bronze.mkdir()
    for index, last_updated in enumerate(TRADED_MS):
        write_bronze(bronze, {
            "success": True,
            "lastUpdated": last_updated,
            "products": {"ENCHANTED_SUGAR_CANE": SUGAR_CANE[index], "TITANIUM_ORE": TITANIUM[index]},
        })
    stage_bronze(spark, str(bronze), str(root / "staging"))
    rows = encode_quotes(read_staged(spark, str(root / "staging")).snapshots).collect()
    by_product = {}
    for row in sorted(rows, key=lambda r: r.source_timestamp):
        by_product.setdefault(row.product_id, []).append(row)
    return by_product


def test_buy_moving_week_counts_instant_buys_from_the_sell_offers(traded):
    before, after = traded["ENCHANTED_SUGAR_CANE"]

    assert after.quick_buy_moving_week - before.quick_buy_moving_week == 19
    assert before.best_sell_amount - after.best_sell_amount == 19
    assert before.quick_buy_volume - after.quick_buy_volume == 19
    assert after.quick_sell_moving_week == before.quick_sell_moving_week


def test_sell_moving_week_counts_instant_sells_into_the_buy_orders(traded):
    before, after = traded["TITANIUM_ORE"]

    assert after.quick_sell_moving_week - before.quick_sell_moving_week == 82
    assert before.best_buy_amount - after.best_buy_amount == 82
    assert before.quick_sell_volume - after.quick_sell_volume == 82
    assert after.quick_buy_moving_week == before.quick_buy_moving_week


# The election resource as stored in bronze at 2026-09-28 21:08:10 UTC, with descriptions
# shortened and the candidate lists cut to two. Every other key and value is as served.
STORED_ELECTION = {
    "success": True,
    "lastUpdated": 1790629690394,
    "mayor": {
        "key": "economist",
        "name": "Diaz",
        "perks": [
            {"name": "Volume Trading", "description": "The available item quantity pe"},
            {"name": "Long Term Investment", "description": "The §belected minister §7will "},
        ],
        "minister": {
            "key": "mining",
            "name": "Cole",
            "perk": {"name": "Mining Fiesta", "description": "§7Schedules 5 §6Mining Fiestas", "minister": True},
        },
        "election": {
            "year": 515,
            "candidates": [
                {"key": "mining", "name": "Cole", "perks": [{"name": "Mining Fiesta", "minister": True}], "votes": 407934},
                {
                    "key": "pets",
                    "name": "Diana",
                    "perks": [{"name": "Pet XP Buff", "minister": False}, {"name": "Sharing is Caring", "minister": True}],
                    "votes": 178521,
                },
            ],
        },
    },
    "current": {
        "year": 516,
        "candidates": [
            {
                "key": "pets",
                "name": "Diana",
                "perks": [
                    {"name": "Mythological Ritual", "minister": False},
                    {"name": "Pet XP Buff", "minister": False},
                    {"name": "Sharing is Caring", "minister": True},
                ],
            },
            {"key": "farming", "name": "Finnegan", "perks": [{"name": "Pest Eradicator", "minister": True}]},
        ],
    },
}


def test_a_stored_election_payload_yields_the_perks_in_force_by_role(spark, tmp_path):
    # A declared schema turns a wrong path into nulls rather than an error, so the paths are
    # pinned against what Hypixel actually served, not against a builder that shares them.
    write_election(tmp_path / "election" / "hr=21", STORED_ELECTION)

    read = read_election(spark, str(tmp_path / "election"))
    rows = read.perks.collect()

    assert sorted((r.role, r.candidate_key, r.candidate_name, r.perk_name) for r in rows) == [
        ("MAYOR", "economist", "Diaz", "Long Term Investment"),
        ("MAYOR", "economist", "Diaz", "Volume Trading"),
        ("MINISTER", "mining", "Cole", "Mining Fiesta"),
    ]
    assert {(r.source_timestamp, r.election_year) for r in rows} == {
        (datetime(2026, 9, 28, 21, 8, 10, 394000), 515)
    }
    assert read.rejects.count() == 0
