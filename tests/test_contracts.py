"""Hypixel's source semantics, checked against the pipeline from a raw payload.

Everything past staging reads sell_offers and buy_orders, so these are the only tests that
start from Hypixel's own field names. A summary is named for what a taker can do, not for
the orders resting in it: buy_summary lists the sell offers an instant buy fills from, and
sell_summary the buy orders an instant sell fills.
"""

import pytest

from tests.builders import entry, write_bronze

from silver.bronze import read_staged, stage_bronze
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
