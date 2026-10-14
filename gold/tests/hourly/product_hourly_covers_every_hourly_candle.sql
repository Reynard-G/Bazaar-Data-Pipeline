-- One row per hourly candle, so no product-hour drops out of the margins or the dashboards.
SELECT candles.candle_rows, hourly.hourly_rows
FROM (SELECT COUNT(*) AS candle_rows FROM {{ ref('fct_quote_candles_1h') }} WHERE dt = {{ run_day() }}) AS candles
CROSS JOIN (SELECT COUNT(*) AS hourly_rows FROM {{ ref('fct_product_hourly') }} WHERE dt = {{ run_day() }}) AS hourly
WHERE candles.candle_rows != hourly.hourly_rows
