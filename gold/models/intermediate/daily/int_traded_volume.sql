{#
    Volume traded per product between consecutive snapshots of one day, from the change in
    Hypixel's weekly totals (design doc 3.3.5, ADR-023). A rise in quick_buy_moving_week is
    instant buys, which consume sell offers; a rise in quick_sell_moving_week is instant
    sells, which fill buy orders. Each side carries its own basis:
      unknown      the side's total fell or is missing, or this is the day's first snapshot,
                   since a day reads only its own quotes, or a reset; the volume is NULL;
      lower_bound  the interval overlaps a roll-off window, or spans a gap of
                   volume_gap_lower_bound_seconds or more, where volume leaving the week can
                   hide trades, or spans a reset;
      exact        otherwise.

    A reset (int_weekly_total_resets) is Hypixel's first publication after a restart, with its
    weekly totals blank. It is skipped in the comparison, so the snapshot after it is compared
    with the one before it, and its own row has no interval. Hypixel restates its totals across
    a restart and loses the trades just before it, so a change across one is at best a lower
    bound: on 2026-10-04 not one product's total rose across it.
#}
{{ config(partitions=[run_day()], cluster_by=['product_id']) }}

WITH resets AS (
  SELECT source_timestamp
  FROM {{ ref('int_weekly_total_resets') }}
  WHERE dt = {{ run_day() }}
),

-- Each snapshot is compared with the product's last earlier snapshot that is not a reset.
-- BigQuery inlines this at each use, so the timestamp is kept apart from the totals: the
-- interval pairs below then read silver without the totals, 0.14 GiB a day less.
compared AS (
  SELECT
    quote.source_timestamp,
    quote.product_id,
    reset.source_timestamp IS NOT NULL AS is_reset,
    quote.quick_buy_moving_week,
    quote.quick_sell_moving_week,
    LAST_VALUE(IF(reset.source_timestamp IS NULL, quote.source_timestamp, NULL) IGNORE NULLS)
      OVER earlier AS previous_timestamp,
    LAST_VALUE(
      IF(
        reset.source_timestamp IS NULL,
        STRUCT(quote.quick_buy_moving_week, quote.quick_sell_moving_week),
        NULL
      )
      IGNORE NULLS
    ) OVER earlier AS previous_totals
  FROM {{ ref('stg_quotes') }} AS quote
  LEFT JOIN resets AS reset
    ON reset.source_timestamp = quote.source_timestamp
  WHERE quote.dt = {{ run_day() }}
  WINDOW earlier AS (
    PARTITION BY quote.product_id
    ORDER BY quote.source_timestamp
    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
  )
),

quotes AS (
  SELECT
    source_timestamp,
    product_id,
    IF(is_reset, NULL, previous_timestamp) AS previous_timestamp,
    IF(is_reset, NULL, quick_buy_moving_week - previous_totals.quick_buy_moving_week) AS buy_week_change,
    IF(is_reset, NULL, quick_sell_moving_week - previous_totals.quick_sell_moving_week) AS sell_week_change
  FROM compared
),

-- Marked once per distinct interval rather than once per quote row: products share the
-- snapshot sequence, so a day has a few thousand intervals against 9.4 million rows.
pairs AS (
  SELECT DISTINCT previous_timestamp, source_timestamp
  FROM quotes
  WHERE previous_timestamp IS NOT NULL
),

intervals_in_windows AS (
  SELECT DISTINCT pair.previous_timestamp, pair.source_timestamp
  FROM pairs AS pair
  CROSS JOIN {{ ref('int_rolloff_windows') }} AS rolloff
  WHERE rolloff.dt = {{ run_day() }}
    -- The interval (previous_timestamp, source_timestamp] overlaps [window_start, window_end).
    AND pair.previous_timestamp < rolloff.window_end
    AND pair.source_timestamp >= rolloff.window_start
),

intervals_across_resets AS (
  SELECT DISTINCT pair.previous_timestamp, pair.source_timestamp
  FROM pairs AS pair
  CROSS JOIN resets
  WHERE pair.previous_timestamp < resets.source_timestamp
    AND resets.source_timestamp < pair.source_timestamp
),

intervals AS (
  SELECT
    quotes.*,
    -- Whole milliseconds: a sum of float seconds comes out differently in each order BigQuery adds it.
    TIMESTAMP_DIFF(quotes.source_timestamp, quotes.previous_timestamp, MILLISECOND) AS interval_ms,
    windowed.source_timestamp IS NOT NULL AS in_rolloff_window,
    across_reset.source_timestamp IS NOT NULL AS spans_reset
  FROM quotes
  LEFT JOIN intervals_in_windows AS windowed
    ON windowed.previous_timestamp = quotes.previous_timestamp
    AND windowed.source_timestamp = quotes.source_timestamp
  LEFT JOIN intervals_across_resets AS across_reset
    ON across_reset.previous_timestamp = quotes.previous_timestamp
    AND across_reset.source_timestamp = quotes.source_timestamp
)

SELECT
  source_timestamp,
  product_id,
  interval_ms,
  IF(buy_week_change >= 0, buy_week_change, NULL) AS instant_buys,
  CASE
    WHEN buy_week_change IS NULL OR buy_week_change < 0 THEN 'unknown'
    WHEN in_rolloff_window OR spans_reset OR interval_ms >= {{ var('volume_gap_lower_bound_seconds') }} * 1000 THEN 'lower_bound'
    ELSE 'exact'
  END AS instant_buys_basis,
  IF(sell_week_change >= 0, sell_week_change, NULL) AS instant_sells,
  CASE
    WHEN sell_week_change IS NULL OR sell_week_change < 0 THEN 'unknown'
    WHEN in_rolloff_window OR spans_reset OR interval_ms >= {{ var('volume_gap_lower_bound_seconds') }} * 1000 THEN 'lower_bound'
    ELSE 'exact'
  END AS instant_sells_basis,
  in_rolloff_window,
  {{ run_day() }} AS dt
FROM intervals
