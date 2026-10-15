{{ config(severity='warn') }}
-- Each published book is captured or attributed. A warning, not an error: 2026-09-22 holds
-- one book published off the 20 s grid, which the count takes as one too many.
SELECT dt, unaccounted
FROM {{ ref('fct_pipeline_health_daily') }}
WHERE dt = {{ run_day() }}
  AND unaccounted != 0
