{#
    The market as a whole, hour by hour (design doc 3.3.15). The median margin is over the
    products the dashboards show by default. The notional values each product's hourly volume
    estimate at its own 7-day average: an activity index in coins, not coins that changed
    hands, since units of different products do not add up and a top-of-book price misprices
    about 40% of traded coins (3.3.5). Guarded and thin products count toward it, since it
    measures activity, not flips.
#}
-- The marts' product clustering does not apply: this table has no product.
{{ config(partitions=[run_day()], cluster_by=['hour_start']) }}

WITH hourly AS (
  SELECT
    hour_start,
    is_guarded,
    mid_price_close,
    PERCENTILE_CONT(IF(is_guarded, NULL, net_margin_pct), 0.5) OVER (PARTITION BY hour_start) AS median_unguarded_margin_pct,
    instant_buys_per_hour_estimate * avg_price_7d AS buys_notional,
    instant_sells_per_hour_estimate * avg_price_7d AS sells_notional
  FROM {{ ref('fct_product_hourly') }}
  WHERE dt = {{ run_day() }}
)

SELECT
  hour_start,
  COUNT(*) AS products_listed,
  COUNTIF(mid_price_close IS NOT NULL) AS products_priced,
  COUNTIF(NOT is_guarded) AS products_unguarded,
  ANY_VALUE(median_unguarded_margin_pct) AS median_net_margin_pct,
  SUM(buys_notional) AS instant_buys_notional,
  COUNT(buys_notional) AS instant_buys_notional_products,
  SUM(sells_notional) AS instant_sells_notional,
  COUNT(sells_notional) AS instant_sells_notional_products,
  {{ run_day() }} AS dt
FROM hourly
GROUP BY hour_start
