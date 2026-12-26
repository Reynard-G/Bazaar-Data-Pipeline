"""Shapes the page's daily file from warehouse rows and Hypixel's item list."""

import datetime

DAYS = 90
LEAST_NAMES = 1000
KEPT_AFTER_TAX = 0.9875
# Wider than the page's own rule (2 to 30% and 50 trades an hour), so an item that joins the
# list during the day already has its past prices.
RECENT_DAYS, MARGINS, LEAST_TRADES = 14, (0.01, 0.40), 35


def is_near_a_flip(noons, npc_price):
    """Whether an item was recently close to the page's rule for listing it."""
    recent = noons[-RECENT_DAYS:]
    sold, bought = (sum(noon[side] or 0 for noon in recent[-7:]) / (7 * 24) for side in ("sold", "bought"))

    def fits(sale, noon):
        return MARGINS[0] <= sale / noon["buy_order"] - 1 <= MARGINS[1]

    priced = [noon for noon in recent if noon["buy_order"]]
    offer = min(sold, bought) >= LEAST_TRADES and any(
        noon["sell_offer"] and fits(noon["sell_offer"] * KEPT_AFTER_TAX, noon) for noon in priced
    )
    return offer or bool(npc_price and sold >= LEAST_TRADES and any(fits(npc_price, noon) for noon in priced))


def rounded(price):
    """Four significant digits, which moves a price by at most 0.05%."""
    return float(f"{price:.4g}") if price else None


def daily_file(rows, items, fills, last_day):
    """The file as web/src/feed.ts reads it (Daily)."""
    dates = [last_day - datetime.timedelta(days=back) for back in range(DAYS - 1, -1, -1)]
    by_item, names = {}, {}
    for row in rows:
        by_item.setdefault(row["product_id"], {})[row["day"]] = row
        names[row["product_id"]] = row["display_name"]
    if len(names) < LEAST_NAMES or not any(last_day in noons for noons in by_item.values()):
        raise ValueError(f"{len(names)} items with prices up to {last_day}, so the last good file stays")

    npc = {item["id"]: item["npc_sell_price"] for item in items if item.get("npc_sell_price") and item["id"] in names}
    history, asks = {}, {}
    for product, noons in sorted(by_item.items()):
        if is_near_a_flip([noons[day] for day in dates if day in noons], npc.get(product)):
            history[product] = [rounded(noons.get(day, {}).get("buy_order")) for day in dates]
            asks[product] = [rounded(noons.get(day, {}).get("sell_offer")) for day in dates]
    return {
        "names": dict(sorted(names.items())),
        "npc": npc,
        "unstackable": sorted(item["id"] for item in items if item.get("unstackable") and item["id"] in names),
        "dates": [day.isoformat() for day in dates],
        "history": history,
        "asks": asks,
        "fills": fills,
    }
