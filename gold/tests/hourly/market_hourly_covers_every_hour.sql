-- One market row for every hour gold_product_hourly holds, and none other.
WITH product_hours AS (
  SELECT DISTINCT hour_start
  FROM {{ ref('gold_product_hourly') }}
  WHERE dt = {{ run_day() }}
),

market_hours AS (
  SELECT hour_start
  FROM {{ ref('gold_market_hourly') }}
  WHERE dt = {{ run_day() }}
)

SELECT COALESCE(product_hours.hour_start, market_hours.hour_start) AS hour_start
FROM product_hours
FULL OUTER JOIN market_hours
  ON market_hours.hour_start = product_hours.hour_start
WHERE product_hours.hour_start IS NULL OR market_hours.hour_start IS NULL
