-- The regime tiles time, so every close falls inside one interval and its margin is taxed.
SELECT product_id, hour_start, close_at
FROM {{ ref('gold_product_hourly') }}
WHERE dt = {{ run_day() }}
  AND close_at IS NOT NULL
  AND bazaar_tax_rate IS NULL
