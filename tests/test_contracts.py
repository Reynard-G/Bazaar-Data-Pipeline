"""Data contract tests for Hypixel SkyBlock Bazaar pipelines.

These tests codify source semantics, schema invariants, and business logic
rules before any transform code (PySpark / dbt) is written.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Reusable Contract Validation Logic (imported or reused in Silver/Gold)
# ---------------------------------------------------------------------------

BASE_TAX_RATE = 0.0125
MIN_PERK_TAX_RATE = 0.0100


def calculate_net_flip_margin(
    sell_price: float,
    buy_price: float,
    tax_rate: float = BASE_TAX_RATE,
) -> tuple[float, float]:
    """Calculates net profit spread and net profit margin percentage after tax.

    Args:
        sell_price: Price realized by filling instant-buy offers (sell offer side).
        buy_price: Price paid by placing instant-sell orders (buy order side).
        tax_rate: Bazaar sales tax rate (default 1.25%, can reduce to 1.00%).

    Returns:
        tuple of (net_spread, net_margin_pct).
        If buy_price <= 0, net_margin_pct is 0.0.
    """
    if buy_price <= 0 or sell_price <= 0:
        return 0.0, 0.0
    after_tax_revenue = sell_price * (1.0 - tax_rate)
    net_spread = after_tax_revenue - buy_price
    net_margin_pct = net_spread / buy_price
    return net_spread, net_margin_pct


def validate_bazaar_envelope(payload: Dict[str, Any]) -> tuple[bool, Optional[str]]:
    """Validates root envelope constraints for raw Bazaar payloads."""
    if not isinstance(payload, dict):
        return False, "Payload is not a JSON object"
    if payload.get("success") is not True:
        return False, "success field is not True"
    last_updated = payload.get("lastUpdated")
    if not isinstance(last_updated, int) or isinstance(last_updated, bool) or last_updated <= 0:
        return False, "lastUpdated must be a positive integer"
    # Basic sanity check on epoch milliseconds: must be after 2020-01-01 (1577836800000)
    if last_updated < 1577836800000:
        return False, f"lastUpdated {last_updated} is prior to 2020-01-01"
    products = payload.get("products")
    if not isinstance(products, dict) or len(products) == 0:
        return False, "products must be a non-empty dictionary"
    return True, None


def validate_order_book_levels(
    levels: List[Dict[str, Any]],
    side: str,
) -> tuple[bool, Optional[str]]:
    """Validates order book depth list constraints.

    side must be 'SELL' (instant-buy offers, buy_summary) or 'BUY' (instant-sell orders, sell_summary).
    """
    if not isinstance(levels, list):
        return False, "Levels must be a list"
    if len(levels) > 30:
        return False, f"Order book depth {len(levels)} exceeds 30 levels maximum"

    last_price: Optional[float] = None
    for idx, order in enumerate(levels):
        if not isinstance(order, dict):
            return False, f"Level {idx} is not an object"
        price = order.get("pricePerUnit")
        amount = order.get("amount")
        order_count = order.get("orders")

        if not isinstance(price, (int, float)) or price <= 0:
            return False, f"Level {idx} pricePerUnit {price} must be > 0"
        if not isinstance(amount, (int, float)) or amount <= 0:
            return False, f"Level {idx} amount {amount} must be > 0"
        if not isinstance(order_count, int) or order_count <= 0:
            return False, f"Level {idx} orders {order_count} must be an integer > 0"

        # Check monotonic ordering
        if last_price is not None:
            if side == "SELL" and price < last_price:
                return False, f"SELL offers (buy_summary) must be monotonically ascending in price: {last_price} -> {price}"
            if side == "BUY" and price > last_price:
                return False, f"BUY orders (sell_summary) must be monotonically descending in price: {last_price} -> {price}"
        last_price = float(price)

    return True, None


def extract_top_of_book(product_data: Dict[str, Any]) -> Dict[str, Any]:
    """Extracts top of book quotes with strict nullability on empty books."""
    buy_summary = product_data.get("buy_summary", [])
    sell_summary = product_data.get("sell_summary", [])

    best_sell_price: Optional[float] = buy_summary[0]["pricePerUnit"] if buy_summary else None
    best_sell_amount: Optional[int] = buy_summary[0]["amount"] if buy_summary else None
    best_sell_orders: Optional[int] = buy_summary[0]["orders"] if buy_summary else None

    best_buy_price: Optional[float] = sell_summary[0]["pricePerUnit"] if sell_summary else None
    best_buy_amount: Optional[int] = sell_summary[0]["amount"] if sell_summary else None
    best_buy_orders: Optional[int] = sell_summary[0]["orders"] if sell_summary else None

    is_crossed = False
    if best_sell_price is not None and best_buy_price is not None:
        is_crossed = best_sell_price < best_buy_price

    return {
        "best_sell_price": best_sell_price,
        "best_sell_amount": best_sell_amount,
        "best_sell_orders": best_sell_orders,
        "best_buy_price": best_buy_price,
        "best_buy_amount": best_buy_amount,
        "best_buy_orders": best_buy_orders,
        "is_crossed": is_crossed,
    }


# ---------------------------------------------------------------------------
# Test Cases
# ---------------------------------------------------------------------------

def test_envelope_validation_success():
    payload = {
        "success": True,
        "lastUpdated": 1789696921012,
        "products": {
            "ENCHANTED_DIAMOND": {
                "product_id": "ENCHANTED_DIAMOND",
                "sell_summary": [{"amount": 512, "pricePerUnit": 1310.5, "orders": 3}],
                "buy_summary": [{"amount": 128, "pricePerUnit": 1402.0, "orders": 1}],
                "quick_status": {
                    "productId": "ENCHANTED_DIAMOND",
                    "sellPrice": 1308.1,
                    "buyPrice": 1405.9,
                    "sellVolume": 100000,
                    "buyVolume": 50000,
                    "sellOrders": 20,
                    "buyOrders": 15,
                    "sellMovingWeek": 700000,
                    "buyMovingWeek": 350000,
                },
            }
        },
    }
    valid, err = validate_bazaar_envelope(payload)
    assert valid is True
    assert err is None


def test_envelope_validation_rejects_malformed():
    # Null lastUpdated
    valid, err = validate_bazaar_envelope({"success": True, "lastUpdated": None, "products": {"A": {}}})
    assert valid is False
    assert "positive integer" in err

    # Outdated timestamp (< 2020)
    valid, err = validate_bazaar_envelope({"success": True, "lastUpdated": 1000, "products": {"A": {}}})
    assert valid is False
    assert "prior to 2020-01-01" in err

    # False success
    valid, err = validate_bazaar_envelope({"success": False, "lastUpdated": 1789696921012, "products": {"A": {}}})
    assert valid is False
    assert "success field is not True" in err

    # Empty products
    valid, err = validate_bazaar_envelope({"success": True, "lastUpdated": 1789696921012, "products": {}})
    assert valid is False
    assert "non-empty dictionary" in err


def test_order_book_depth_cap_and_monotony():
    # Buy summary (sell offers) must be ascending in price
    valid_sell_offers = [
        {"amount": 100, "pricePerUnit": 10.0, "orders": 1},
        {"amount": 200, "pricePerUnit": 10.5, "orders": 2},
        {"amount": 500, "pricePerUnit": 11.0, "orders": 5},
    ]
    valid, err = validate_order_book_levels(valid_sell_offers, side="SELL")
    assert valid is True

    # Out of order sell offers (not ascending)
    invalid_sell_offers = [
        {"amount": 100, "pricePerUnit": 12.0, "orders": 1},
        {"amount": 200, "pricePerUnit": 10.5, "orders": 2},
    ]
    valid, err = validate_order_book_levels(invalid_sell_offers, side="SELL")
    assert valid is False
    assert "monotonically ascending" in err

    # Sell summary (buy orders) must be descending in price
    valid_buy_orders = [
        {"amount": 50, "pricePerUnit": 9.5, "orders": 1},
        {"amount": 100, "pricePerUnit": 9.0, "orders": 2},
        {"amount": 300, "pricePerUnit": 8.5, "orders": 3},
    ]
    valid, err = validate_order_book_levels(valid_buy_orders, side="BUY")
    assert valid is True

    # Out of order buy orders (not descending)
    invalid_buy_orders = [
        {"amount": 50, "pricePerUnit": 8.5, "orders": 1},
        {"amount": 100, "pricePerUnit": 9.0, "orders": 2},
    ]
    valid, err = validate_order_book_levels(invalid_buy_orders, side="BUY")
    assert valid is False
    assert "monotonically descending" in err

    # Exceeding 30 levels
    oversized = [{"amount": 1, "pricePerUnit": 1.0 + i * 0.1, "orders": 1} for i in range(31)]
    valid, err = validate_order_book_levels(oversized, side="SELL")
    assert valid is False
    assert "exceeds 30 levels" in err


def test_top_of_book_extraction_and_empty_summaries():
    # Normal product
    product = {
        "product_id": "ENCHANTED_DIAMOND",
        "buy_summary": [{"amount": 100, "pricePerUnit": 1400.0, "orders": 2}],
        "sell_summary": [{"amount": 50, "pricePerUnit": 1300.0, "orders": 1}],
    }
    quotes = extract_top_of_book(product)
    assert quotes["best_sell_price"] == 1400.0
    assert quotes["best_buy_price"] == 1300.0
    assert quotes["is_crossed"] is False

    # Thin product with empty summaries: MUST be None, never 0.0
    thin_product = {
        "product_id": "OBSCURE_TROPHY_FISH",
        "buy_summary": [],
        "sell_summary": [],
    }
    thin_quotes = extract_top_of_book(thin_product)
    assert thin_quotes["best_sell_price"] is None
    assert thin_quotes["best_buy_price"] is None
    assert thin_quotes["best_sell_amount"] is None
    assert thin_quotes["is_crossed"] is False


def test_crossed_book_detection():
    # Crossed book: best sell offer is LOWER than best buy order
    crossed_product = {
        "product_id": "GLITCHED_ITEM",
        "buy_summary": [{"amount": 100, "pricePerUnit": 100.0, "orders": 1}],
        "sell_summary": [{"amount": 50, "pricePerUnit": 120.0, "orders": 1}],
    }
    quotes = extract_top_of_book(crossed_product)
    assert quotes["best_sell_price"] == 100.0
    assert quotes["best_buy_price"] == 120.0
    assert quotes["is_crossed"] is True


def test_top_of_book_differs_from_quick_status():
    """Confirms contract invariant: quick_status buyPrice/sellPrice are NOT top-of-book."""
    product = {
        "product_id": "STOCK_OF_STONKS",
        "buy_summary": [
            {"amount": 10, "pricePerUnit": 15000.0, "orders": 1},
            {"amount": 50, "pricePerUnit": 16000.0, "orders": 3},
        ],
        "sell_summary": [
            {"amount": 10, "pricePerUnit": 14000.0, "orders": 1},
            {"amount": 50, "pricePerUnit": 13000.0, "orders": 2},
        ],
        "quick_status": {
            "buyPrice": 15833.33,  # 2% weighted average
            "sellPrice": 13166.67,  # 2% weighted average
        },
    }
    quotes = extract_top_of_book(product)
    assert quotes["best_sell_price"] != product["quick_status"]["buyPrice"]
    assert quotes["best_buy_price"] != product["quick_status"]["sellPrice"]
    assert quotes["best_sell_price"] == 15000.0
    assert quotes["best_buy_price"] == 14000.0


def test_tax_and_net_spread_calculation():
    # Buy at 100, sell at 101 (1% nominal margin)
    # With 1.25% tax: net revenue = 101 * (1 - 0.0125) = 99.7375 -> net loss (-0.2625)
    net_spread, net_margin = calculate_net_flip_margin(sell_price=101.0, buy_price=100.0, tax_rate=0.0125)
    assert net_spread < 0.0
    assert net_margin < 0.0
    assert math.isclose(net_spread, -0.2625, abs_tol=1e-4)

    # Buy at 100, sell at 110 (10% nominal margin)
    # With 1.25% tax: net revenue = 110 * 0.9875 = 108.625 -> net spread = +8.625, margin = 8.625%
    net_spread, net_margin = calculate_net_flip_margin(sell_price=110.0, buy_price=100.0, tax_rate=0.0125)
    assert net_spread > 0.0
    assert math.isclose(net_spread, 8.625, abs_tol=1e-4)
    assert math.isclose(net_margin, 0.08625, abs_tol=1e-4)

    # Perk-adjusted 1.00% tax test
    net_spread_perk, net_margin_perk = calculate_net_flip_margin(sell_price=110.0, buy_price=100.0, tax_rate=MIN_PERK_TAX_RATE)
    assert net_spread_perk > net_spread
    assert math.isclose(net_spread_perk, 8.90, abs_tol=1e-4)


def test_catalog_mismatch_contract_left_join_handling():
    """Tests the ADR-005 contract: unmatched Bazaar products must be retained with is_bazaar_native=True."""
    # Simulated items catalog (dim_products)
    items_catalog = {
        "ENCHANTED_DIAMOND": {"name": "Enchanted Diamond", "category": "MINING"},
        "SUPER_COMPACTOR_3000": {"name": "Super Compactor 3000", "category": "MECHANICAL"},
    }

    bazaar_product_ids = [
        "ENCHANTED_DIAMOND",
        "ENCHANTMENT_ULTIMATE_ONE_FOR_ALL_1",  # Enchantment book absent in items catalog
        "SHARD_KUUDRA",                        # Shard absent in items catalog
    ]

    joined_dim: List[Dict[str, Any]] = []
    exceptions: List[str] = []

    for pid in bazaar_product_ids:
        item = items_catalog.get(pid)
        if item is not None:
            joined_dim.append({
                "product_id": pid,
                "name": item["name"],
                "category": item["category"],
                "is_bazaar_native": False,
            })
        else:
            joined_dim.append({
                "product_id": pid,
                "name": pid.replace("_", " ").title(),
                "category": "UNMAPPED",
                "is_bazaar_native": True,
            })
            exceptions.append(pid)

    # 100% of bazaar products must be retained
    assert len(joined_dim) == len(bazaar_product_ids)
    assert len(exceptions) == 2
    assert "ENCHANTMENT_ULTIMATE_ONE_FOR_ALL_1" in exceptions
    assert "SHARD_KUUDRA" in exceptions
    assert joined_dim[0]["is_bazaar_native"] is False
    assert joined_dim[1]["is_bazaar_native"] is True
