{{ config(severity='warn') }}
-- Each published book is captured or attributed. Only a shortfall warns: books published off
-- the 20 s grid make the count one too many on about a quarter of days (7 of 25 from
-- 2026-09-19 to 10-13, always -1, as the retired analysis/completeness.sql found).
SELECT dt, unaccounted
FROM {{ ref('fct_pipeline_health_daily') }}
WHERE dt = {{ run_day() }}
  AND unaccounted > 0
