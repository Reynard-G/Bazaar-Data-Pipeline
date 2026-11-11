{{ config(severity='warn') }}
-- Silver holding more books than the fetch log counts means a run's log line never reached
-- Cloud Logging, not a lost book (one each on 2026-10-23 and 10-27), so it only warns.
-- Coverage then reads that many books low.
SELECT health.dt, health.captured_snapshots, silver.snapshots
FROM {{ ref('fct_pipeline_health_daily') }} AS health
CROSS JOIN (
  SELECT COUNT(DISTINCT source_timestamp) AS snapshots
  FROM {{ ref('stg_snapshots') }}
  WHERE dt = {{ run_day() }}
) AS silver
WHERE health.dt = {{ run_day() }}
  AND silver.snapshots > health.captured_snapshots
