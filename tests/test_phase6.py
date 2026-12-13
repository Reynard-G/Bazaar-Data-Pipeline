"""Exercise the checked-in dbt checks with local rows, without a cloud connection."""

import json
from datetime import date, datetime
from pathlib import Path

import pytest
import yaml
from jinja2 import Environment, StrictUndefined

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "gold"
INFRA = ROOT / "infra"
DAY = "2026-09-21"


def check(con, path, **variables):
    settings = yaml.safe_load((GOLD / "dbt_project.yml").read_text())["vars"]
    settings.update(day=DAY, silver_publications_from=DAY)
    settings.update(variables)
    sql = Environment(undefined=StrictUndefined).from_string((GOLD / "tests" / path).read_text()).render(
        source=lambda _, name: name, ref=lambda name: name, var=settings.get,
        run_day=lambda: f"DATE '{DAY}'", config=lambda **kwargs: "",
    )
    # BigQuery names the UNNEST column with the relation alias. DuckDB needs both.
    return con.sql(sql.replace("AS requested_day", "AS days_list(requested_day)")).fetchall()


@pytest.fixture
def gate(con):
    con.execute("""
        CREATE MACRO generate_date_array(a, b) AS generate_series(a, b, INTERVAL 1 DAY)::DATE[];
        CREATE TABLE quotes AS SELECT DATE '2026-09-21' dt, unnest([
            TIMESTAMP '2026-09-21 00:00:01', TIMESTAMP '2026-09-21 23:59:40'
        ]) source_timestamp;
        CREATE TABLE snapshots AS SELECT *, 1 AS product_count FROM quotes;
        CREATE TABLE publications AS SELECT DATE '2026-09-21' dt, 'complete' AS status, 2 quotes, 2 snapshots;
    """)
    return lambda **kwargs: check(con, "silver/quotes_day_is_complete.sql", **kwargs)


@pytest.mark.parametrize("damage", [
    "DELETE FROM publications",
    "UPDATE publications SET status = 'publishing'",
    "UPDATE publications SET quotes = 3",
    "UPDATE publications SET snapshots = 3",
    "DELETE FROM snapshots WHERE hour(source_timestamp) = 0",
    "UPDATE snapshots SET product_count = 2",
    "INSERT INTO snapshots SELECT * FROM snapshots LIMIT 1",
    "UPDATE quotes SET source_timestamp = source_timestamp - INTERVAL 30 MINUTE WHERE hour(source_timestamp) = 23;"
    "UPDATE snapshots SET source_timestamp = source_timestamp - INTERVAL 30 MINUTE WHERE hour(source_timestamp) = 23",
    "UPDATE quotes SET source_timestamp = source_timestamp + INTERVAL 1 SECOND",
    "UPDATE quotes SET source_timestamp = source_timestamp - INTERVAL 30 MINUTE WHERE hour(source_timestamp) = 23",
])
def test_day_gate_rejects_inconsistent_data(con, gate, damage):
    assert gate() == []
    con.execute(damage)
    assert len(gate()) == 1


def test_range_gate_reports_a_missing_day_and_accepts_legacy_partitions(con, gate):
    con.execute("DELETE FROM publications")
    assert gate(silver_publications_from="2026-09-22") == []
    result = gate(preflight_start="2026-09-20", silver_publications_from="2026-09-22")
    assert [row[0] for row in result] == [date(2026, 9, 20)]
    con.execute("INSERT INTO publications VALUES ('2026-09-21', 'publishing', 2, 2)")
    assert gate(silver_publications_from="2026-09-22")
    con.execute("DELETE FROM publications")
    con.execute("DELETE FROM quotes WHERE hour(source_timestamp) = 0")
    con.execute("DELETE FROM snapshots WHERE hour(source_timestamp) = 0")
    assert gate(silver_publications_from="2026-09-22")


def test_reconciliation_compares_timestamps_in_both_directions(con):
    con.execute("""
        CREATE TABLE stg_fetch_log(source VARCHAR, outcome VARCHAR, last_updated_at TIMESTAMP, dt DATE);
        INSERT INTO stg_fetch_log VALUES
          ('bazaar','stored','2026-09-21 01:00:00','2026-09-21'),
          ('bazaar','duplicate','2026-09-21 01:00:00','2026-09-21'),
          ('bazaar','duplicate','2026-09-21 23:59:55','2026-09-22'),
          ('items','stored','2026-09-21 02:00:00','2026-09-21'),
          ('bazaar','sink_error','2026-09-21 03:00:00','2026-09-21');
        CREATE TABLE stg_snapshots AS SELECT DATE '2026-09-21' dt, unnest([
            TIMESTAMP '2026-09-21 01:00:00', TIMESTAMP '2026-09-21 07:00:00'
        ]) source_timestamp;
    """)
    lake = "pipeline/pipeline_lake_holds_every_capture.sql"
    log = "pipeline/pipeline_log_counts_every_silver_book.sql"
    assert check(con, lake) == [(datetime(2026, 9, 21, 23, 59, 55),)]
    assert check(con, log) == [(datetime(2026, 9, 21, 7),)]
    con.execute("UPDATE stg_snapshots SET source_timestamp = '2026-09-21 23:59:55' WHERE hour(source_timestamp) = 7")
    assert check(con, lake) == check(con, log) == []


def workflow(name):
    document = yaml.safe_load((INFRA / "workflows" / f"gold-{name}.yaml").read_text())
    return {name: step for item in document["main"]["steps"] for name, step in item.items()}


def test_preflight_precedes_backfill_writes_and_nightly_rejects_open_days():
    steps = workflow("backfill")
    assert list(steps).index("silver") < list(steps).index("preflight") < list(steps).index("prep")
    command = steps["preflight"]["args"]["job_args"]
    assert all(key in command for key in ['"test"', 'quotes_day_is_complete', 'preflight_start', '+ start +', '+ end +'])
    nightly = workflow("nightly")
    assert list(nightly).index("validate_day") < list(nightly).index("silver")
    assert ">= " in nightly["validate_day"]["switch"][0]["condition"]


def test_alerts_cover_source_errors_and_successful_but_late_tasks():
    folder = INFRA / "monitoring"
    policy = json.loads((folder / "collector-items-fetch-failed.json").read_text())
    condition = policy["conditions"][0]["conditionMatchedLog"]["filter"]
    for outcome in ["http_error", "network_error", "quarantined", "sink_error"]:
        assert f'jsonPayload.outcome="{outcome}"' in condition
    delay = json.loads((folder / "collector-dispatch-delay.json").read_text())
    threshold = delay["conditions"][0]["conditionThreshold"]
    assert "queue/task_attempt_delays" in threshold["filter"]
    assert "bazaar-fanout" in threshold["filter"]
    assert threshold["thresholdValue"] == 10000


def test_unit_suite_is_automatic_and_runs_after_the_main_build():
    steps = workflow("nightly")
    assert list(steps).index("gold") < list(steps).index("weekly_unit_tests")
    weekly = steps["weekly_unit_tests"]["switch"][0]
    assert "% 7" in weekly["condition"]
    args = weekly["steps"][0]["test_gold"]["args"]["job_args"]
    assert '"test"' in args and '"--select", "test_type:unit"' in args


def test_duplicate_snapshot_fails_even_without_a_legacy_marker(con, gate):
    con.execute("DELETE FROM publications")
    con.execute("INSERT INTO snapshots SELECT * FROM snapshots LIMIT 1")
    assert gate(silver_publications_from="2026-09-22")
