# Hypixel SkyBlock Bazaar Data Pipeline

A batch data pipeline on Google Cloud that records the Hypixel SkyBlock Bazaar order book
every 20 seconds, keeps the history the API throws away, and turns it into tested,
partitioned Parquet tables and dbt marts on BigQuery.

The Bazaar is a player-run commodities market of 2,197 products. Its API returns only the
current order book, so a flip (buy low, sell high) that looks profitable right now says
nothing about whether it lasted or could be filled. This project exists to answer one
question with tested data: **which flip margins are real?** A real margin is wide enough
after the 1.25% tax on the sale, backed by enough volume to fill, and lasts long enough to
act on.

## Status

| Stage | State |
| :--- | :--- |
| Collector (bronze) | Live since 2026-09-18 |
| Bronze to silver batch (DuckDB; PySpark until 2026-10-08) | Nightly since 2026-09-20 |
| Gold marts (dbt on BigQuery) | Built nightly since 2026-10-14: candles, hourly product and market tables, margin episodes, the flip mart and the pipeline SLO |
| Orchestration | Cloud Workflows runs silver then dbt each night at 01:00 UTC, and backfills as parallel job executions |
| Dashboards (Grafana Cloud) | Flip Finder, NPC Flips, Product and Pipeline Health, and a public [Market page](https://calmcookie2755.grafana.net/public-dashboards/0ead57d66927403686a43a456a791b5b) |
| Outage drill | Done 2026-11-11: a 20-minute stop alerted 15.6 minutes after the last fetch |
| Reconciliation | Set aside: the independent Bazaar history's API needs a paid subscription |

## Architecture

```mermaid
flowchart LR
  S[Cloud Scheduler<br/>every minute] --> T[Cloud Tasks<br/>every 20 s]
  T --> C[Collector<br/>Cloud Run service]
  H[Hypixel Bazaar API] --> C
  C -->|raw gzipped JSON,<br/>keyed by source time| B[(GCS bronze)]
  C -->|one structured log line per run| L[(BigQuery ops<br/>fetch log)]
  W[Cloud Workflows<br/>nightly] --> P
  W --> G
  B --> P[Silver batch<br/>DuckDB on a Cloud Run job]
  P --> V[(GCS silver<br/>Parquet, zstd)]
  V -->|BigLake external tables| G[dbt gold marts<br/>BigQuery]
  G --> D[Grafana dashboards,<br/>one public]
```

Data flows one way. The collector stores each response byte for byte and never rewrites
it. The silver job rebuilds any single day from bronze alone, so a fix to a transform is
applied by rebuilding days rather than by patching tables.

## Measured so far

Every figure here comes from production data, not from projection.

**Collection.** Hypixel publishes a new book every 20 seconds, 4,320 a day.

| Day (UTC) | Snapshots captured | Coverage |
| :--- | ---: | ---: |
| 2026-09-19 | 4,269 | 98.82% |
| 2026-09-20 | 4,250 | 98.38% |
| 2026-09-21 | 4,288 | 99.26% |
| 2026-09-22 | 3,917 | 90.67% |
| 2026-09-23 | 4,312 | 99.81% |
| 2026-09-24 | 4,318 | 99.95% |
| 2026-09-25 | 4,319 | 99.98% |
| **First seven days** | **29,673** | **98.13%** |

Every missed snapshot is attributed to a cause from the fetch log by
[`fct_missed_snapshots`](gold/models/marts/pipeline/daily/fct_missed_snapshots.sql), built
nightly with the rest of gold and shown on the Pipeline Health dashboard; it replaced a
one-off query in October after matching it on every day for 30 days. Over the first 30 days,
2026-09-19 to 10-18, the lake holds 128,376 of the 129,600 books Hypixel published: 99.06%
coverage against the 99% target. Collector availability was 99.83% against 99.9%, most of
the shortfall 150 books between 03:00 and 08:00 UTC on 2026-10-16 that were never
dispatched for a fetch.

Of the 567 missed over the first seven days, 380 fall in one
2 h 10 min window on 2026-09-22 when Hypixel answered every request with HTTP 502 or 504;
without that day, coverage was 99.37%. Another 166 were fetches that ran a few seconds
after publication and were served the previous book. On 2026-09-23 the collector moved
from fetching 4 seconds after each 20-second step to 8, and with Hypixel's publication
times unchanged across the switch, those misses fell from 8 of about 3,650 snapshots
before it to 3 of about 9,300 after. The remaining 21 had no fetch in their window at
all: 8 before the scheduling fix described below, 7 during the outage, 4 in one Cloud
Tasks stall and 2 others, none since 2026-09-22. Counting those against the collector
gives it an availability of 99.93%.

**Transformation.** One full day, 2026-09-21:

| | Rows | Size |
| :--- | ---: | ---: |
| Bronze (4,288 gzipped JSON objects) | | 1.98 GB |
| `quotes` (top of book per product per snapshot) | 9.4M | 48 MB |

A day builds in 72 to 180 seconds on 4 vCPU and 8 GiB, peaking at 6.4 GiB. PySpark built
the same days in 258 to 683 seconds on 4 vCPU and 16 GiB, peaking at 11 to 13.8 GiB.

**Correctness.**

- Rebuilding every day from 2026-09-18 to 10-07 on DuckDB reproduced each table's row
  count from its PySpark build, and 2026-09-21 and 10-04 matched row for row.
- The end-to-end test builds a day twice and compares every output file byte for byte.
- A gold build of 2026-10-04 on the DuckDB silver passed 197 of 197 dbt models and tests.

**Cost.** About $2.40 a month at current volumes, modelled from measured request counts,
latencies and object sizes, and mostly inside the free tier. Storage is the one cost that
grows: bronze adds about 2 GB a day. Cloud Run compute, measured over 2026-10-11 to 11-09,
used 162,281 of the 180,000 vCPU-seconds free each month: 137,186 for the collector,
18,812 for silver's 33 nightly builds and 6,283 for dbt.

## Design decisions

- **Source-time keys, exact bytes.** Objects are named by the API's `lastUpdated`, not
  fetch time, and gzipped with `mtime=0`, so repeat polls of one book land on one
  deterministic object.
- **Append-only by permission.** The collector's identity can create objects and nothing
  else. A probe showed an upload precondition (`if_generation_match=0`) returns 412 on
  an existing name even without read access, so the existence check was removed and the
  read role with it.
- **Sub-minute polling without paying to wait.** Cron stops at one minute, and sleeping
  inside a request bills the whole wait. Cloud Tasks holds the 20-second offsets instead.
  Each minutely tick also schedules the next minute ahead of time, because Cloud
  Scheduler was measured arriving up to 36 seconds late.
- **One machine is enough.** A day is about 2 GB of gzipped JSON in and 50 MB of Parquet
  out, and the source fixes that volume. Silver moved from PySpark to a single DuckDB
  process: about three times faster at half the memory, with identical output. The full order
  book is no longer kept as its own table; bronze keeps every book, so any book walk can
  be rebuilt from it.
- **Parse once, count from output.** Bronze is parsed once per build. Row counts are read
  back from the written files, so a count describes what landed, not an intermediate
  result.
- **Rebuild a day, touch only that day.** Every table is partitioned by UTC day. A rebuild
  replaces only that day's partition, with one file written under a hidden name and then
  renamed, sorted so that a rebuild is byte-identical. The day is written even when a table
  has no rows for it, so a rebuild that stops producing rows clears the old ones. Time
  values come from the requested date as epoch UTC, never from the clock or the host's
  zone.
- **Nothing is silently dropped.** Unparseable objects go to a `rejects` table. Crossed
  books, products with no orders and books whose levels are out of order or unpriced go to
  an `exceptions` table. Products missing from the item catalogue, about half the market,
  are kept in the product dimension and flagged there.
- **A public dashboard at a fixed cost.** The Market page's range is snapped to whole UTC
  days and no query reads the clock, so each query's text is the same all day and BigQuery's
  result cache serves every view after the first without billing. Viewers cannot change the
  range.
- **Bronze is kept indefinitely.** The API keeps no history, so deleted raw data is gone
  for good, not just from this bucket.

## Source traps

The Bazaar API is easy to misread. Wherever the silver tables depend on one of these, a
test pins it.

- `buy_summary` holds **sell offers** (what you buy from instantly) and `sell_summary`
  holds **buy orders**. The names describe the taker's action, not the order.
- `quick_status.buyPrice` and `sellPrice` are volume-weighted averages of the top 2% of
  orders, not top of book. Prices are derived from the order book summaries instead.
- A thin product can have an empty side. Its top of book is null, never zero: a zero
  price would read as a free item and an infinite margin.
- The response says to cache for 60 seconds, but the book changes every 20. Polling at
  60 seconds captured one book in three.
- 53% of Bazaar products (tiered enchanted books, shards, faction items) have no entry in
  the item catalogue, so the catalogue join is a left join.
- Only selling is taxed: 1.25%, or 1% with an account upgrade. Buying is untaxed, although
  the in-game instant-buy preview shows a price with tax added. The rate is not constant
  either: one mayor, Derpy, quadruples it for his term.

## Silver tables

| Table | Grain | Partitioned by |
| :--- | :--- | :--- |
| `quotes` | One row per product per snapshot | day |
| `snapshots` | One row per snapshot, with the gap since the previous one | day |
| `dim_products` | Item catalogue attributes, versioned as SCD Type 2 | build day |
| `exceptions` | One row per anomaly, summarised per product | build day |
| `rejects` | One row per object that failed to parse | build day |
| `election` | One row per mayor and minister perk per hourly payload | day |

## Running it

Python 3.11 or 3.12.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Collect a Bazaar snapshot, the item catalogue and the current mayor into a local lake:

```bash
export USER_AGENT="your-app/0.1 (+https://github.com/you/repo)"
.venv/bin/python -m collector --source bazaar --sink local --local-root data
.venv/bin/python -m collector --source items --sink local --local-root data
.venv/bin/python -m collector --source election --sink local --local-root data
```

Build silver for the day just collected (UTC):

```bash
.venv/bin/python -m silver --date "$(date -u +%F)" --lake data
```

## Layout

```text
collector/   Cloud Run service: fetch, validate, store, fan out sub-minute tasks
silver/      DuckDB batch: bronze to silver tables, quality checks
gold/        dbt project on BigQuery: trading regime, volume, candles, margin episodes, marts
grafana/     Dashboards as JSON, applied through Grafana's API, and the queries they share
infra/       BigQuery DDL (datasets, silver's external tables) and the Cloud Workflows
analysis/    SQL over the fetch log (collection completeness)
tests/       Unit, contract, end-to-end and dashboard tests (196)
```

## Roadmap

1. **Done:** gold marts in dbt on BigQuery, with margin episodes found by gaps-and-islands
   and a flip table answering "best flips as of time T"; the nightly run and backfills on
   Cloud Workflows; four Grafana dashboards, one of them public.
2. **Done 2026-11-11:** a deliberate 20-minute collector outage, which alerted 15.6 minutes
   after the last fetch and cost 59 books. A daily agreement check against an independent
   Bazaar history is set aside: that history's API needs a paid subscription.
3. **Streaming (stretch):** rolling spreads computed from a live feed.
