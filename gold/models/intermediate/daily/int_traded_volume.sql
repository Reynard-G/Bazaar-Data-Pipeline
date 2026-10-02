{#
    Volume traded per product between consecutive snapshots of one day, from the change in
    Hypixel's weekly totals (design doc 3.3.5, ADR-023). A rise in quick_buy_moving_week is
    instant buys, which consume sell offers; a rise in quick_sell_moving_week is instant
    sells, which fill buy orders. Each side carries its own basis:
      unknown      the side's total fell or is missing, or this is the day's first snapshot,
                   since a day reads only its own quotes; the volume is NULL;
      lower_bound  inside a roll-off window, or across a gap of volume_gap_lower_bound_seconds
                   or more, where volume leaving the week can hide trades;
      exact        otherwise.
#}
{{ config(partitions=[run_day()], cluster_by=['product_id']) }}

WITH quotes AS (
  SELECT
    source_timestamp,
    product_id,
    quick_buy_moving_week - LAG(quick_buy_moving_week) OVER by_product AS buy_week_change,
    quick_sell_moving_week - LAG(quick_sell_moving_week) OVER by_product AS sell_week_change,
    TIMESTAMP_DIFF(source_timestamp, LAG(source_timestamp) OVER by_product, MILLISECOND) / 1000 AS interval_seconds
  FROM {{ ref('stg_quotes') }}
  WHERE dt = {{ run_day() }}
  WINDOW by_product AS (PARTITION BY product_id ORDER BY source_timestamp)
),

-- Marked once per snapshot rather than once per quote row: a day has about 4,320 snapshots
-- and 50 windows, against 9.4 million quote rows.
snapshots_in_windows AS (
  SELECT DISTINCT snapshot.source_timestamp
  FROM (SELECT DISTINCT source_timestamp FROM quotes) AS snapshot
  CROSS JOIN {{ ref('int_rolloff_windows') }} AS rolloff
  WHERE rolloff.dt = {{ run_day() }}
    AND snapshot.source_timestamp >= rolloff.window_start
    AND snapshot.source_timestamp < rolloff.window_end
),

intervals AS (
  SELECT
    quotes.*,
    snapshots_in_windows.source_timestamp IS NOT NULL AS in_rolloff_window
  FROM quotes
  LEFT JOIN snapshots_in_windows
    ON snapshots_in_windows.source_timestamp = quotes.source_timestamp
)

SELECT
  source_timestamp,
  product_id,
  interval_seconds,
  IF(buy_week_change >= 0, buy_week_change, NULL) AS instant_buys,
  CASE
    WHEN buy_week_change IS NULL OR buy_week_change < 0 THEN 'unknown'
    WHEN in_rolloff_window OR interval_seconds >= {{ var('volume_gap_lower_bound_seconds') }} THEN 'lower_bound'
    ELSE 'exact'
  END AS instant_buys_basis,
  IF(sell_week_change >= 0, sell_week_change, NULL) AS instant_sells,
  CASE
    WHEN sell_week_change IS NULL OR sell_week_change < 0 THEN 'unknown'
    WHEN in_rolloff_window OR interval_seconds >= {{ var('volume_gap_lower_bound_seconds') }} THEN 'lower_bound'
    ELSE 'exact'
  END AS instant_sells_basis,
  in_rolloff_window,
  {{ run_day() }} AS dt
FROM intervals
