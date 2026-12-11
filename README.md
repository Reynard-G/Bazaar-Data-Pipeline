# Hypixel SkyBlock Bazaar Data Pipeline

A data pipeline on Google Cloud that records the Hypixel SkyBlock Bazaar order book every
20 seconds, keeps the history the API throws away, and builds tested tables and dashboards
from it.

The Bazaar is a player-run market of about 2,260 products. Its API returns only the current
order book, so a flip (buy low, sell high) that looks profitable right now says nothing
about whether it lasted or could be filled. This pipeline is built to answer which margins
are real: wide enough after the 1.25% sales tax, backed by enough volume to fill, and open
long enough to act on.

It has been collecting since 2026-09-18. The public
[Market dashboard](https://calmcookie2755.grafana.net/public-dashboards/0ead57d66927403686a43a456a791b5b)
shows some of the output.

## How it works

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

The collector stores each response byte for byte, named by the API's own timestamp, so
repeat fetches of one book land on one object. Its service account can create objects and
nothing else, so raw data cannot be overwritten. Cron stops at one minute, so Cloud Tasks
holds the 20-second offsets instead of a request sleeping and billing for the wait.

Each night a DuckDB job turns a day of raw JSON (about 2 GB) into Parquet (about 50 MB),
and dbt builds the marts on BigQuery: candles, hourly product and market tables, margin
episodes and a flip table. Any day can be rebuilt from the raw data alone, and a rebuild
writes byte-identical files. Bad payloads and odd books are kept in `rejects` and
`exceptions` tables rather than dropped.

## Results

- The lake holds 128,376 of the 129,600 books Hypixel published in the first 30 days
  (99.06%, against a 99% target). The fetch log attributes every missed book to a cause.
- A day builds in 72 to 180 seconds on DuckDB. The PySpark version it replaced took 258 to
  683 seconds with twice the memory. Rebuilding 20 days on DuckDB reproduced every
  table's row count, and two days matched row for row.
- It costs about $2.40 a month, mostly inside the free tier.
- In a deliberate 20-minute outage on 2026-11-11, the alert fired 15.6 minutes after the
  last fetch.

## API quirks

- `buy_summary` holds sell offers and `sell_summary` holds buy orders. The names describe
  the taker's action.
- `quick_status` prices are weighted averages over the top of the book, not the best price,
  so prices come from the order book instead.
- A thin product can have an empty side. Its price is null, never zero, which would read
  as a free item.
- The response says to cache for 60 seconds, but the book changes every 20. Polling every
  minute captured one book in three.
- About half the Bazaar's products have no entry in Hypixel's items API: enchanted books,
  shards, faction items and essences.
- Only selling is taxed, and one mayor, Derpy, quadruples the rate while in office.

## Running it locally

Python 3.11 or 3.12.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Collect a Bazaar snapshot, the item catalogue and the current mayor into a local lake, then
build silver for today (UTC):

```bash
export USER_AGENT="your-app/0.1 (+https://github.com/you/repo)"
.venv/bin/python -m collector --source bazaar --sink local --local-root data
.venv/bin/python -m collector --source items --sink local --local-root data
.venv/bin/python -m collector --source election --sink local --local-root data
.venv/bin/python -m silver --date "$(date -u +%F)" --lake data
```
