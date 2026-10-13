-- Within a day each run starts after the previous one ends, and two runs in the same state
-- are only ever separated by a gap of more than max_bridge_seconds.
SELECT product_id, run_start_at, previous_run_end_at
FROM (
  SELECT
    product_id,
    run_start_at,
    run_end_at,
    is_open,
    LAG(run_end_at) OVER by_time AS previous_run_end_at,
    LAG(is_open) OVER by_time AS previous_is_open
  FROM {{ ref('int_margin_runs') }}
  WHERE dt = {{ run_day() }}
  WINDOW by_time AS (PARTITION BY product_id ORDER BY run_start_at)
)
WHERE run_end_at < run_start_at
  OR run_start_at <= previous_run_end_at
  OR (
    is_open = previous_is_open
    AND TIMESTAMP_DIFF(run_start_at, previous_run_end_at, MILLISECOND) <= {{ var('max_bridge_seconds') }} * 1000
  )
