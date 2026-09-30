-- The day gate: returns the day unless silver's quotes for it exist and end within
-- day_end_tolerance_seconds of midnight. External tables give no consistency guarantee while
-- silver rewrites a day, and a day built before it ended looks complete but is not. In
-- dbt build a failure here skips every model downstream of silver.quotes.
SELECT
  {{ run_day() }} AS day,
  last_snapshot
FROM (
  SELECT MAX(source_timestamp) AS last_snapshot
  FROM {{ source('silver', 'quotes') }}
  WHERE dt = {{ run_day() }}
)
WHERE last_snapshot IS NULL
  OR last_snapshot < TIMESTAMP_SUB(
    TIMESTAMP(DATE_ADD({{ run_day() }}, INTERVAL 1 DAY)),
    INTERVAL {{ var('day_end_tolerance_seconds') }} SECOND
  )
