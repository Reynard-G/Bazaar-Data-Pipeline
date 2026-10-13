{#
    Margin episodes (design doc 3.3.7, ADR-027): the open runs of int_margin_runs, joined
    across midnight when no more than max_bridge_seconds separate one run's last snapshot
    from the next run's first. Within a day two open runs are always separated by a closed
    run or a longer gap, so only midnight joins them. How an episode started and ended is
    read from the runs either side of it. Facts only: consumers decide viability.

    from_day and before_day, SQL DATE expressions, bound the runs read. gold_margin_episodes
    reads every day. gold_product_priors reads only the days before its as-of date, so each
    episode is what was known at that midnight: one still open then ends as data_end at its
    last open snapshot, and its volume counts only the runs read.
#}
{% macro margin_episodes(from_day=none, before_day=none) -%}
WITH neighbours AS (
  SELECT
    *,
    TIMESTAMP_DIFF(run_start_at, LAG(run_end_at) OVER by_time, MILLISECOND) AS gap_before_ms,
    LAG(is_open) OVER by_time AS previous_is_open,
    TIMESTAMP_DIFF(LEAD(run_start_at) OVER by_time, run_end_at, MILLISECOND) AS gap_after_ms,
    LEAD(run_start_at) OVER by_time AS next_run_start_at
  FROM {{ ref('int_margin_runs') }}
  WHERE TRUE
    {%- if from_day is not none %}
    AND dt >= {{ from_day }}
    {%- endif %}
    {%- if before_day is not none %}
    AND dt < {{ before_day }}
    {%- endif %}
  WINDOW by_time AS (PARTITION BY product_id ORDER BY run_start_at)
),

open_runs AS (
  SELECT
    *,
    COUNTIF(NOT continues_episode) OVER (PARTITION BY product_id ORDER BY run_start_at) AS episode_number
  FROM (
    SELECT
      *,
      COALESCE(
        previous_is_open AND gap_before_ms <= {{ var('max_bridge_seconds') }} * 1000,
        FALSE
      ) AS continues_episode
    FROM neighbours
  )
  WHERE is_open
),

episodes AS (
  SELECT
    product_id,
    MIN(run_start_at) AS started_at,
    MAX(run_end_at) AS last_open_at,
    SUM(snapshots) AS snapshots_open,
    SUM(mean_net_margin_pct * snapshots) / SUM(snapshots) AS mean_net_margin_pct,
    MAX(max_net_margin_pct) AS max_net_margin_pct,
    MIN(min_net_margin_pct) AS min_net_margin_pct,
    ARRAY_AGG(
      STRUCT(gap_before_ms, net_margin_pct_at_open, best_buy_price_at_open, best_sell_price_at_open)
      ORDER BY run_start_at
      LIMIT 1
    )[OFFSET(0)] AS first_run,
    ARRAY_AGG(
      STRUCT(gap_after_ms, next_run_start_at)
      ORDER BY run_start_at DESC
      LIMIT 1
    )[OFFSET(0)] AS last_run,
    MIN(min_best_buy_amount) AS min_best_buy_amount,
    MIN(min_best_sell_amount) AS min_best_sell_amount,
    SUM(instant_buys_exact) AS instant_buys_exact,
    -- Each run's seconds are whole milliseconds; summed as floats they vary with the order.
    SUM(CAST(ROUND(instant_buys_exact_seconds * 1000) AS INT64)) / 1000 AS instant_buys_exact_seconds,
    SUM(instant_sells_exact) AS instant_sells_exact,
    SUM(CAST(ROUND(instant_sells_exact_seconds * 1000) AS INT64)) / 1000 AS instant_sells_exact_seconds,
    IF(LOGICAL_AND(tax_basis = 'reviewed'), 'reviewed', 'assumed_base') AS tax_basis
  FROM open_runs
  GROUP BY product_id, episode_number
),

causes AS (
  SELECT
    *,
    CASE
      WHEN first_run.gap_before_ms IS NULL THEN 'data_start'
      WHEN first_run.gap_before_ms > {{ var('max_bridge_seconds') }} * 1000 THEN 'collection_gap'
      ELSE 'margin_opened'
    END AS started_by,
    -- A later open run within max_bridge_seconds would have joined this episode, so a near
    -- neighbour after the last run is always closed.
    CASE
      WHEN last_run.gap_after_ms IS NULL THEN 'data_end'
      WHEN last_run.gap_after_ms > {{ var('max_bridge_seconds') }} * 1000 THEN 'collection_gap'
      ELSE 'margin_closed'
    END AS ended_by
  FROM episodes
)

SELECT
  TO_HEX(MD5(CONCAT(product_id, '|', FORMAT_TIMESTAMP('%FT%H:%M:%E6SZ', started_at)))) AS episode_id,
  product_id,
  started_at,
  last_open_at,
  IF(ended_by = 'margin_closed', last_run.next_run_start_at, NULL) AS closed_at,
  TIMESTAMP_DIFF(last_open_at, started_at, MILLISECOND) / 1000 AS duration_seconds,
  started_by,
  ended_by,
  ended_by != 'margin_closed' AS is_censored,
  snapshots_open,
  mean_net_margin_pct,
  max_net_margin_pct,
  min_net_margin_pct,
  first_run.net_margin_pct_at_open,
  first_run.best_buy_price_at_open,
  first_run.best_sell_price_at_open,
  min_best_buy_amount,
  min_best_sell_amount,
  instant_buys_exact,
  instant_buys_exact_seconds,
  instant_sells_exact,
  instant_sells_exact_seconds,
  tax_basis
FROM causes
{%- endmacro %}
