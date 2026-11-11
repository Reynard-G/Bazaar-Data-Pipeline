-- Every book the fetch log counts as captured must be in silver. More captures than silver
-- snapshots means a logged write that never landed, a book the lake lacks.
SELECT health.dt, health.captured_snapshots, silver.snapshots
FROM {{ ref('fct_pipeline_health_daily') }} AS health
CROSS JOIN (
  SELECT COUNT(DISTINCT source_timestamp) AS snapshots
  FROM {{ ref('stg_snapshots') }}
  WHERE dt = {{ run_day() }}
) AS silver
WHERE health.dt = {{ run_day() }}
  AND health.captured_snapshots > silver.snapshots
