-- The movers keep price-banded rows and leave out only thin ones (Reynard, 2026-10-05).
WITH ranked AS (
  SELECT product_id, hour_start, FALSE AS keeps_price_bands FROM {{ ref('top_margin_pct') }}
  UNION ALL SELECT product_id, hour_start, FALSE FROM {{ ref('top_margin_coins') }}
  UNION ALL SELECT product_id, hour_start, FALSE FROM {{ ref('top_margin_x_demand') }}
  UNION ALL SELECT product_id, hour_start, FALSE FROM {{ ref('top_demand') }}
  UNION ALL SELECT product_id, hour_start, TRUE FROM {{ ref('top_movers') }}
)

SELECT ranked.product_id, ranked.hour_start
FROM ranked
JOIN {{ ref('gold_product_hourly') }} AS hourly
  ON hourly.product_id = ranked.product_id
  AND hourly.hour_start = ranked.hour_start
WHERE hourly.dt = {{ run_day() }}
  AND IF(ranked.keeps_price_bands, COALESCE(hourly.is_thin, TRUE), hourly.is_guarded)
