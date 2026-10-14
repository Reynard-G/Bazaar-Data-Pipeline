-- A flip is ranked exactly when it is unguarded with positive coins per hour (spec 2026-10-14).
SELECT as_of, product_id
FROM {{ ref('gold_flips_hourly') }}
WHERE dt = {{ run_day() }}
  AND (rank IS NOT NULL) != COALESCE(NOT is_guarded AND margin_coins_per_hour > 0, FALSE)
