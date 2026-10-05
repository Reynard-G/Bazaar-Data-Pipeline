-- A reset that int_weekly_total_resets misses, a partial one for example, would count a week
-- of trades when the totals return. From 2026-09-18 to 10-04, at most 2 products' totals went
-- from positive to zero or missing in one snapshot outside a reset, and about 1,860 in each.
WITH changes AS (
  SELECT
    source_timestamp,
    (LAG(quick_buy_moving_week) OVER by_product > 0 AND COALESCE(quick_buy_moving_week, 0) = 0)
      OR (LAG(quick_sell_moving_week) OVER by_product > 0 AND COALESCE(quick_sell_moving_week, 0) = 0)
      AS is_blanked
  FROM {{ ref('stg_quotes') }}
  WHERE dt = {{ run_day() }}
  WINDOW by_product AS (PARTITION BY product_id ORDER BY source_timestamp)
)

SELECT source_timestamp, COUNTIF(is_blanked) AS blanked_products
FROM changes
WHERE source_timestamp NOT IN (
  SELECT source_timestamp
  FROM {{ ref('int_weekly_total_resets') }}
  WHERE dt = {{ run_day() }}
)
GROUP BY source_timestamp
HAVING blanked_products >= 20
