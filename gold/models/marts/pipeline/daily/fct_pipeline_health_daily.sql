{#
    One row per UTC day of the pipeline's own health (design doc section 6): the SLOs, from
    the fetch log and fct_missed_snapshots; collection and book quality, from silver; and
    silver's build, from its log line. Captures are books published on the day, wherever the
    run fell; run counts, lag and latency are runs fetched on the day. Latency is the HTTP
    fetch alone, not the whole collect request, which only Cloud Run's request latency
    measures. Percentiles are exact, so a rebuilt day gives the same row.
#}
{{ config(partitions=[run_day()]) }}

WITH runs AS (
  SELECT outcome, fetched_at, last_updated_at, source_lag_ms, latency_ms
  FROM {{ ref('stg_fetch_log') }}
  WHERE source = 'bazaar'
    AND dt BETWEEN {{ run_day() }} AND DATE_ADD({{ run_day() }}, INTERVAL 1 DAY)
),

collector AS (
  SELECT
    COUNT(DISTINCT IF(
      outcome IN ('stored', 'duplicate') AND DATE(last_updated_at) = {{ run_day() }}, last_updated_at, NULL
    )) AS captured_snapshots,
    COUNTIF(DATE(fetched_at) = {{ run_day() }} AND outcome = 'stored') AS runs_stored,
    COUNTIF(DATE(fetched_at) = {{ run_day() }} AND outcome = 'duplicate') AS runs_duplicate,
    COUNTIF(DATE(fetched_at) = {{ run_day() }} AND outcome = 'http_error') AS runs_http_error,
    COUNTIF(DATE(fetched_at) = {{ run_day() }} AND outcome = 'network_error') AS runs_network_error,
    COUNTIF(DATE(fetched_at) = {{ run_day() }} AND outcome = 'sink_error') AS runs_sink_error,
    COUNTIF(DATE(fetched_at) = {{ run_day() }} AND outcome = 'quarantined') AS runs_quarantined,
    COUNTIF(DATE(fetched_at) = {{ run_day() }}) AS runs
  FROM runs
),

lags AS (
  SELECT DISTINCT
    PERCENTILE_CONT(source_lag_ms, 0.5) OVER () AS source_lag_p50_ms,
    PERCENTILE_CONT(source_lag_ms, 0.95) OVER () AS source_lag_p95_ms
  FROM runs
  WHERE outcome = 'stored' AND DATE(fetched_at) = {{ run_day() }}
),

latency AS (
  SELECT DISTINCT PERCENTILE_CONT(latency_ms, 0.5) OVER () AS fetch_latency_p50_ms
  FROM runs
  WHERE DATE(fetched_at) = {{ run_day() }}
),

misses AS (
  SELECT
    COUNTIF(cause = 'source_unavailable') AS missed_source_unavailable,
    COUNTIF(cause = 'published_late') AS missed_published_late,
    COUNTIF(cause = 'sink_failed') AS missed_sink_failed,
    COUNTIF(cause = 'no_fetch') AS missed_no_fetch,
    COUNTIF(cause = 'unexplained') AS missed_unexplained,
    COUNT(*) AS missed
  FROM {{ ref('fct_missed_snapshots') }}
  WHERE dt = {{ run_day() }}
),

collection AS (
  SELECT
    COUNTIF(gap_before_seconds > 25) AS gaps_over_25s,
    MAX(gap_before_seconds) AS longest_gap_seconds,
    MIN(product_count) AS products_per_snapshot_min,
    MAX(product_count) AS products_per_snapshot_max
  FROM {{ ref('stg_snapshots') }}
  WHERE dt = {{ run_day() }}
),

books AS (
  SELECT
    COUNT(*) AS quote_rows,
    COUNTIF(is_crossed) AS crossed_rows,
    COUNTIF(best_buy_price IS NULL OR best_sell_price IS NULL) AS empty_side_rows
  FROM {{ ref('stg_quotes') }}
  WHERE dt = {{ run_day() }}
),

exceptions AS (
  SELECT
    COUNTIF(exception_type = 'LEVEL_ORDER') AS exceptions_level_order,
    COUNTIF(exception_type = 'CROSSED_BOOK') AS exceptions_crossed_book,
    COUNTIF(exception_type = 'ZERO_VOLUME') AS exceptions_zero_volume
  FROM {{ ref('stg_exceptions') }}
  WHERE dt = {{ run_day() }}
),

silver AS (
  SELECT
    ARRAY_AGG(
      STRUCT(elapsed_seconds, memory_peak_gib, memory_limit_gib, quotes, snapshots, products, rejects)
      ORDER BY built_at DESC LIMIT 1
    )[SAFE_OFFSET(0)] AS build
  FROM {{ ref('stg_silver_builds') }}
  WHERE dt = {{ run_day() }}
    -- A day's build line is logged after the day; bounding built_at, the log table's
    -- partition, skips every earlier day instead of reading the whole log.
    AND built_at >= TIMESTAMP({{ run_day() }})
)

SELECT
  {{ var('snapshots_per_day') }} AS expected_snapshots,
  collector.captured_snapshots,
  misses.missed_source_unavailable,
  misses.missed_published_late,
  misses.missed_sink_failed,
  misses.missed_no_fetch,
  misses.missed_unexplained,
  collector.captured_snapshots / {{ var('snapshots_per_day') }} AS coverage_pct,
  1 - (misses.missed_no_fetch + misses.missed_sink_failed) / {{ var('snapshots_per_day') }} AS collector_availability_pct,
  {{ var('snapshots_per_day') }} - collector.captured_snapshots - misses.missed AS unaccounted,
  collector.runs_stored,
  collector.runs_duplicate,
  collector.runs_http_error,
  collector.runs_network_error,
  collector.runs_sink_error,
  collector.runs_quarantined,
  SAFE_DIVIDE(
    collector.runs_http_error + collector.runs_network_error + collector.runs_sink_error + collector.runs_quarantined,
    collector.runs
  ) AS failure_rate_pct,
  lags.source_lag_p50_ms,
  lags.source_lag_p95_ms,
  latency.fetch_latency_p50_ms,
  collection.gaps_over_25s,
  collection.longest_gap_seconds,
  collection.products_per_snapshot_min,
  collection.products_per_snapshot_max,
  books.quote_rows,
  books.crossed_rows,
  books.empty_side_rows,
  SAFE_DIVIDE(books.crossed_rows, books.quote_rows) AS crossed_pct,
  SAFE_DIVIDE(books.empty_side_rows, books.quote_rows) AS empty_side_pct,
  exceptions.exceptions_level_order,
  exceptions.exceptions_crossed_book,
  exceptions.exceptions_zero_volume,
  silver.build.elapsed_seconds AS silver_elapsed_seconds,
  silver.build.memory_peak_gib AS silver_memory_peak_gib,
  silver.build.memory_limit_gib AS silver_memory_limit_gib,
  silver.build.quotes AS silver_quotes,
  silver.build.snapshots AS silver_snapshots,
  silver.build.products AS silver_products,
  silver.build.rejects AS silver_rejects,
  {{ run_day() }} AS dt
FROM collector
CROSS JOIN misses
CROSS JOIN collection
CROSS JOIN books
CROSS JOIN exceptions
CROSS JOIN silver
LEFT JOIN lags ON TRUE
LEFT JOIN latency ON TRUE
-- A day before the fetch log's first whole day cannot be measured.
WHERE {{ run_day() }} >= DATE '{{ var("fetch_log_first_day") }}'
