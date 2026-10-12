{#
    How contested the top of each book is, per product and hour (design doc 3.3.11). Each
    side is compared between consecutive snapshots no more than max_bridge_seconds apart,
    both priced and neither crossed. On the buy-order side a higher best price is an outbid
    and a lower one a retreat; on the sell-offer side a lower best price is an undercut and a
    higher one a retreat. A move reversed within one interval is invisible, so the counts are
    lower bounds.

    A run is an unchanged best price on one side. Its tenure is known only when it starts and
    ends with an observed move; a run that starts at the day's first snapshot or after a gap,
    an empty side or a crossed snapshot, or that ends at one of them or at the day's end, is
    censored. Moves and observed seconds go to the hour of an interval's later snapshot; a
    run goes to the hour it starts.
#}
{{ config(partitions=[run_day()], cluster_by=['product_id']) }}

WITH sides AS (
  SELECT
    quote.product_id,
    quote.source_timestamp,
    side,
    IF(quote.is_crossed, NULL, IF(side = 'BUY', quote.best_buy_price, quote.best_sell_price)) AS price
  FROM {{ ref('stg_quotes') }} AS quote
  CROSS JOIN UNNEST(['BUY', 'SELL']) AS side
  WHERE quote.dt = {{ run_day() }}
),

intervals AS (
  SELECT
    *,
    TIMESTAMP_DIFF(source_timestamp, previous_timestamp, MILLISECOND) AS interval_ms,
    COALESCE(
      TIMESTAMP_DIFF(source_timestamp, previous_timestamp, MILLISECOND) <= {{ var('max_bridge_seconds') }} * 1000
        AND price IS NOT NULL
        AND previous_price IS NOT NULL,
      FALSE
    ) AS is_observed
  FROM (
    SELECT
      *,
      LAG(source_timestamp) OVER by_side AS previous_timestamp,
      LAG(price) OVER by_side AS previous_price
    FROM sides
    WINDOW by_side AS (PARTITION BY product_id, side ORDER BY source_timestamp)
  )
),

moves AS (
  SELECT
    *,
    CASE
      WHEN NOT is_observed OR price = previous_price THEN NULL
      WHEN side = 'BUY' AND price > previous_price THEN 'outbid'
      WHEN side = 'SELL' AND price < previous_price THEN 'undercut'
      ELSE 'retreat'
    END AS move
  FROM intervals
),

activity AS (
  SELECT
    product_id,
    side,
    TIMESTAMP_TRUNC(source_timestamp, HOUR) AS hour_start,
    COUNTIF(move IN ('outbid', 'undercut')) AS competing_moves,
    COUNTIF(move = 'retreat') AS retreats,
    -- Whole milliseconds, divided once: a sum of float seconds varies with the order it is added in.
    SUM(IF(is_observed, interval_ms, 0)) / 1000 AS observed_seconds
  FROM moves
  GROUP BY product_id, side, hour_start
),

runs AS (
  SELECT
    product_id,
    side,
    run_number,
    MIN(source_timestamp) AS started_at,
    -- Only a run's first snapshot starts it, so this is whether the run began with a move.
    LOGICAL_OR(starts_run AND move IS NOT NULL) AS starts_with_move
  FROM (
    SELECT
      *,
      COUNTIF(starts_run) OVER (PARTITION BY product_id, side ORDER BY source_timestamp) AS run_number
    FROM (
      SELECT *, NOT is_observed OR move IS NOT NULL AS starts_run
      FROM moves
      WHERE price IS NOT NULL
    )
  )
  GROUP BY product_id, side, run_number
),

run_tenures AS (
  SELECT
    product_id,
    side,
    TIMESTAMP_TRUNC(started_at, HOUR) AS hour_start,
    starts_with_move AND COALESCE(LEAD(starts_with_move) OVER by_run, FALSE) AS is_completed,
    TIMESTAMP_DIFF(LEAD(started_at) OVER by_run, started_at, MILLISECOND) / 1000 AS tenure_seconds
  FROM runs
  WINDOW by_run AS (PARTITION BY product_id, side ORDER BY run_number)
),

tenure_by_hour AS (
  SELECT
    product_id,
    side,
    hour_start,
    COUNTIF(is_completed) AS completed_runs,
    COUNTIF(NOT is_completed) AS censored_runs,
    MAX(median_tenure_seconds) AS median_tenure_seconds
  FROM (
    SELECT
      *,
      PERCENTILE_CONT(IF(is_completed, tenure_seconds, NULL), 0.5)
        OVER (PARTITION BY product_id, side, hour_start) AS median_tenure_seconds
    FROM run_tenures
  )
  GROUP BY product_id, side, hour_start
),

by_side AS (
  SELECT
    activity.*,
    COALESCE(tenure.completed_runs, 0) AS completed_runs,
    COALESCE(tenure.censored_runs, 0) AS censored_runs,
    tenure.median_tenure_seconds
  FROM activity
  LEFT JOIN tenure_by_hour AS tenure
    USING (product_id, side, hour_start)
)

SELECT
  product_id,
  hour_start,
  MAX(IF(side = 'BUY', competing_moves, NULL)) AS buy_outbids,
  MAX(IF(side = 'BUY', retreats, NULL)) AS buy_retreats,
  MAX(IF(side = 'BUY', observed_seconds, NULL)) AS buy_observed_seconds,
  MAX(IF(side = 'BUY', completed_runs, NULL)) AS buy_completed_runs,
  MAX(IF(side = 'BUY', censored_runs, NULL)) AS buy_censored_runs,
  MAX(IF(side = 'BUY', median_tenure_seconds, NULL)) AS buy_top_tenure_median_seconds,
  MAX(IF(side = 'SELL', competing_moves, NULL)) AS sell_undercuts,
  MAX(IF(side = 'SELL', retreats, NULL)) AS sell_retreats,
  MAX(IF(side = 'SELL', observed_seconds, NULL)) AS sell_observed_seconds,
  MAX(IF(side = 'SELL', completed_runs, NULL)) AS sell_completed_runs,
  MAX(IF(side = 'SELL', censored_runs, NULL)) AS sell_censored_runs,
  MAX(IF(side = 'SELL', median_tenure_seconds, NULL)) AS sell_top_tenure_median_seconds,
  {{ run_day() }} AS dt
FROM by_side
GROUP BY product_id, hour_start
