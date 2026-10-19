"""The Live flips panel scores Hypixel's book in a Grafana SQL expression. bazaar-grafana
cannot read the trading rules seed or dbt's vars, so the expression carries copies of them,
and these tests fail when a copy drifts from gold.
"""

import csv
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def live_flips_expression():
    dashboard = json.loads((ROOT / "grafana/dashboards/flips.json").read_text())
    panel = next(panel for panel in dashboard["panels"] if panel["title"] == "Live flips")
    return next(target["expression"] for target in panel["targets"] if target.get("type") == "sql")


def gold_value(name):
    with open(ROOT / "gold/seeds/trading_rules.csv", newline="") as seed:
        rules_in_force = {row["rule_name"]: row["value"] for row in csv.DictReader(seed) if not row["valid_to"]}
    if name in rules_in_force:
        return float(rules_in_force[name])
    # dbt_project.yml is read as text: PyYAML is not a test dependency.
    var = re.search(rf"^\s+{name}:\s*([\d.]+)\s*$", (ROOT / "gold/dbt_project.yml").read_text(), re.MULTILINE)
    return float(var.group(1))


@pytest.mark.parametrize(
    ("name", "copy_pattern"),
    [
        ("instant_buy_confirm_above_average", r"A\.best_sell_price / B\.avg_price_7d > ([\d.]+)"),
        ("instant_sell_confirm_below_average", r"A\.best_buy_price / B\.avg_price_7d < ([\d.]+)"),
        ("max_units_per_order", r"LEAST\(demand_per_hour, ([\d.]+)\)"),
        ("thin_demand_per_week", r"LEAST\(B\.instant_buys_7d, B\.instant_sells_7d\) < ([\d.]+)"),
        ("episode_min_margin_pct", r"net_margin_coins / best_buy_price > ([\d.]+)"),
    ],
)
def test_live_flips_copies_match_gold(name, copy_pattern):
    copy = re.search(copy_pattern, live_flips_expression())

    assert copy, f"the Live flips expression no longer holds its copy of {name}"
    assert float(copy.group(1)) == gold_value(name)
