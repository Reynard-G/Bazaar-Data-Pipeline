-- The fetch log and silver must agree on the books held: equal on all 13 days measured
-- (2026-10-01 to 10-13). A difference means a capture the lake lacks, or the reverse.
SELECT health.dt, health.captured_snapshots, silver.snapshots
FROM {{ ref('fct_pipeline_health_daily') }} AS health
CROSS JOIN (
  SELECT COUNT(DISTINCT source_timestamp) AS snapshots
  FROM {{ ref('stg_snapshots') }}
  WHERE dt = {{ run_day() }}
) AS silver
WHERE health.dt = {{ run_day() }}
  AND health.captured_snapshots != silver.snapshots
