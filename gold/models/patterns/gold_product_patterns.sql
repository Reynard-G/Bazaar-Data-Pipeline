{#
    When each product's spread is widest and its demand highest (design doc 3.3.12): per UTC
    hour, for every day and for each weekday, over the pattern_window_days ending at the day
    built. Every hour counts, guarded or not, since the patterns describe the product rather
    than flips. window_end records the day built, so a dashboard can state the window: a
    backfill of older days rewinds the table until the newest day is built again.
#}
{{ config(cluster_by=['product_id']) }}

WITH hours AS (
  SELECT
    product_id,
    DATE(hour_start) AS observed_on,
    UPPER(FORMAT_TIMESTAMP('%a', hour_start)) AS weekday,
    EXTRACT(HOUR FROM hour_start) AS hour_of_day,
    SAFE_DIVIDE(best_sell_close - best_buy_close, best_buy_close) AS spread_pct,
    net_margin_pct,
    instant_buys_per_hour_estimate,
    instant_sells_per_hour_estimate,
    buy_outbids_per_hour,
    sell_undercuts_per_hour
  FROM {{ ref('gold_product_hourly') }}
  WHERE dt BETWEEN DATE_SUB({{ run_day() }}, INTERVAL {{ var('pattern_window_days') - 1 }} DAY) AND {{ run_day() }}
),

-- Each hour is counted in its weekday's cell and in the 'ALL' cell.
cells AS (
  SELECT
    hours.*,
    day_group,
    PERCENTILE_CONT(spread_pct, 0.5) OVER cell AS median_spread_pct,
    PERCENTILE_CONT(net_margin_pct, 0.5) OVER cell AS median_net_margin_pct
  FROM hours
  CROSS JOIN UNNEST(['ALL', hours.weekday]) AS day_group
  WINDOW cell AS (PARTITION BY product_id, day_group, hour_of_day)
)

SELECT
  product_id,
  day_group,
  hour_of_day,
  COUNT(DISTINCT observed_on) AS days_observed,
  COUNT(*) AS hours_observed,
  ANY_VALUE(median_spread_pct) AS median_spread_pct,
  ANY_VALUE(median_net_margin_pct) AS median_net_margin_pct,
  AVG(instant_buys_per_hour_estimate) AS mean_instant_buys_per_hour,
  AVG(instant_sells_per_hour_estimate) AS mean_instant_sells_per_hour,
  AVG(buy_outbids_per_hour) AS mean_buy_outbids_per_hour,
  AVG(sell_undercuts_per_hour) AS mean_sell_undercuts_per_hour,
  SAFE_DIVIDE(COUNTIF(net_margin_pct > 0), COUNT(net_margin_pct)) AS positive_margin_share,
  COUNT(DISTINCT observed_on) < {{ var('pattern_min_days') }} AS is_sparse,
  {{ run_day() }} AS window_end
FROM cells
GROUP BY product_id, day_group, hour_of_day
