"""The Live flips panel scores Hypixel's book in a Grafana SQL expression. bazaar-grafana
cannot read the trading rules seed or dbt's vars, so the expression carries copies of them,
and these tests fail when a copy drifts from gold.

Panels that show mayor terms carry copies of grafana/queries/mayor_*.sql, since dashboard JSON
cannot include files; the mayor tests fail when a copy drifts, and the market tests keep the
public dashboard C free of anything a logged-out viewer could use to bypass BigQuery's cache.
"""

import csv
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def live_expression(name="flips", title="Live flips"):
    dashboard = json.loads((ROOT / f"grafana/dashboards/{name}.json").read_text())
    panel = next(panel for panel in dashboard["panels"] if panel["title"] == title)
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
    copy = re.search(copy_pattern, live_expression())

    assert copy, f"the Live flips expression no longer holds its copy of {name}"
    assert float(copy.group(1)) == gold_value(name)


@pytest.mark.parametrize(
    ("name", "copy_pattern"),
    [
        ("npc_sell_cap", r"([\d.]+) / B\.npc_sell_price"),
        ("instant_sell_confirm_below_average", r"A\.best_buy_price / B\.avg_price_7d < ([\d.]+)"),
        ("thin_demand_per_week", r"B\.instant_sells_7d < ([\d.]+)"),
        ("max_units_per_order", r"AS DECIMAL\(20, 6\)\) \* ([\d.]+)"),
    ],
)
def test_live_npc_flips_copies_match_gold(name, copy_pattern):
    copy = re.search(copy_pattern, live_expression("npc_flips", "Live NPC flips"))

    assert copy, f"the Live NPC flips expression no longer holds its copy of {name}"
    assert float(copy.group(1)) == gold_value(name)


WIKI = "https://hypixelskyblock.minecraft.wiki/w/"
MAYOR_REFIDS = {"mayors": "mayor_bands", "mayor_strip": "mayor_strip"}
MAYOR_DASHBOARDS = ["market", "product"]
BAND_MATCHERS = (".*(even|odd).*", ".*even.*", ".*odd.*")


def dashboard(name):
    return json.loads((ROOT / f"grafana/dashboards/{name}.json").read_text())


def panels(board):
    return [panel for top in board["panels"] for panel in [top, *top.get("panels", [])]]


def query(name):
    return (ROOT / f"grafana/queries/{name}.sql").read_text().rstrip("\n")


def with_target(board, ref_id):
    return [panel for panel in panels(board) if ref_id in {target.get("refId") for target in panel.get("targets", [])}]


def band_overrides(panel):
    return [override for override in panel["fieldConfig"]["overrides"] if override["matcher"]["options"] in BAND_MATCHERS]


def test_mayor_queries_share_one_terms_definition():
    texts = {name: query(name) for name in MAYOR_REFIDS.values()}

    assert all(text.count("\n)\nSELECT") == 1 for text in texts.values())
    assert len({text.split("\n)\nSELECT")[0] for text in texts.values()}) == 1


@pytest.mark.parametrize("name", MAYOR_DASHBOARDS)
def test_mayor_copies_match_their_query(name):
    targets = [target for panel in panels(dashboard(name)) for target in panel.get("targets", [])
               if target.get("refId") in MAYOR_REFIDS]

    assert {target["refId"] for target in targets} == set(MAYOR_REFIDS)
    for target in targets:
        assert target["rawSql"] == query(MAYOR_REFIDS[target["refId"]]), target["refId"]


@pytest.mark.parametrize("name", MAYOR_DASHBOARDS)
def test_mayor_panels_line_up(name):
    board, market = dashboard(name), dashboard("market")
    reference_bands = band_overrides(with_target(market, "mayors")[0])
    reference_strip = with_target(market, "mayor_strip")[0]

    assert len(reference_bands) == 3
    for panel in with_target(board, "mayors") + with_target(board, "mayor_strip"):
        assert (panel["gridPos"]["x"], panel["gridPos"]["w"]) == (0, 24), panel["id"]
        assert panel["fieldConfig"]["defaults"]["custom"]["axisWidth"] == 100, panel["id"]
    for panel in with_target(board, "mayors"):
        assert band_overrides(panel) == reference_bands, panel["id"]
    for panel in with_target(board, "mayor_strip"):
        assert panel["fieldConfig"] == reference_strip["fieldConfig"], panel["id"]
        assert panel["options"] == reference_strip["options"], panel["id"]


def test_market_is_public_safe():
    board = dashboard("market")

    assert board["templating"]["list"] == []
    assert board["links"] == []
    assert board["time"] == {"from": "now-30d/d", "to": "now-1d/d"}
    assert board["timezone"] == "utc"
    for panel in panels(board):
        assert "links" not in panel, panel["id"]
        if panel["type"] != "row":
            assert panel.get("description"), panel["id"]
        for target in panel.get("targets", []):
            assert "CURRENT_" not in target["rawSql"], panel["id"]
            if "`gold.fct_" in target["rawSql"]:
                assert "dt BETWEEN" in target["rawSql"] or "dt =" in target["rawSql"], panel["id"]
        field_config = panel.get("fieldConfig", {})
        links = field_config.get("defaults", {}).get("links", []) + [
            link for override in field_config.get("overrides", []) for prop in override["properties"]
            if prop["id"] == "links" for link in prop["value"]]
        assert all(link["url"].startswith(WIKI) for link in links), panel["id"]


@pytest.mark.parametrize("title", ["Coverage", "Collector availability", "p95 source lag, last day"])
def test_market_slo_stats_match_dashboard_d(title):
    def stat_sql(name):
        return next(panel for panel in panels(dashboard(name)) if panel["title"] == title)["targets"][0]["rawSql"]

    assert stat_sql("market") == stat_sql("health")


@pytest.mark.parametrize(("name", "panel_id", "series"), [
    ("market", 6, ["instant_buys", "instant_sells"]),
    ("product", 5, ["exact", "lower_bound"]),
    ("product", 6, ["exact", "lower_bound"]),
    ("product", 10, ["instant_buys", "instant_sells"]),
])
def test_banded_series_have_pinned_names(name, panel_id, series):
    panel = next(panel for panel in panels(dashboard(name)) if panel["id"] == panel_id)
    pinned = {override["matcher"]["options"]: {prop["id"] for prop in override["properties"]}
              for override in panel["fieldConfig"]["overrides"] if override["matcher"]["id"] == "byRegexp"}

    for field in series:
        assert {"displayName", "color"} <= pinned.get(f".*{field}.*", set()), field


def test_product_stack_is_strip_prices_volumes():
    board = dashboard("product")
    ordered = sorted(panels(board), key=lambda panel: (panel["gridPos"]["y"], panel["gridPos"]["x"]))
    strip = with_target(board, "mayor_strip")[0]
    start = ordered.index(strip)

    assert {panel["id"] for panel in with_target(board, "mayors")} == {3, 4, 5, 6, 10}
    assert [panel["id"] for panel in ordered[start:start + 6]] == [strip["id"], 3, 4, 5, 6, 10]


@pytest.mark.parametrize("name", MAYOR_DASHBOARDS)
def test_perks_show_only_in_the_strip_tooltip(name):
    assert with_target(dashboard(name), "mayor_perks") == []


@pytest.mark.parametrize("title", ["Top movers, last gold hour", "Most traded, last 7 days"])
def test_market_tables_are_full_width(title):
    panel = next(panel for panel in panels(dashboard("market")) if panel["title"] == title)

    assert (panel["gridPos"]["x"], panel["gridPos"]["w"]) == (0, 24)


@pytest.mark.parametrize("title", ["Top movers, last gold hour", "Most traded, last 7 days"])
def test_market_tables_fall_back_to_the_last_built_day(title):
    # Between midnight UTC and the nightly build the range's last day has no partition yet.
    sql = next(panel for panel in panels(dashboard("market")) if panel["title"] == title)["targets"][0]["rawSql"]

    assert sql.count("dt BETWEEN DATE_SUB(DATE($__timeTo()), INTERVAL 1 DAY) AND DATE($__timeTo())") == 2
    assert "dt = DATE($__timeTo())" not in sql
