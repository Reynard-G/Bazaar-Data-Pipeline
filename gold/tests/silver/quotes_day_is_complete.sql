-- Validate one UTC day, or every requested day before a backfill writes any models.
-- Missing publications are allowed only for historical days before the rollout.
{% set first_day = "DATE '" ~ var('preflight_start', var('day')) ~ "'" %}
WITH requested AS (
  SELECT requested_day AS dt
  FROM UNNEST(GENERATE_DATE_ARRAY({{ first_day }}, {{ run_day() }})) AS requested_day
),
books AS (
  SELECT dt, source_timestamp, COUNT(*) AS products
  FROM {{ source('silver', 'quotes') }}
  WHERE dt BETWEEN {{ first_day }} AND {{ run_day() }}
  GROUP BY dt, source_timestamp
),
snapshots AS (
  SELECT dt, source_timestamp, product_count
  FROM {{ source('silver', 'snapshots') }}
  WHERE dt BETWEEN {{ first_day }} AND {{ run_day() }}
),
days AS (
  SELECT
    dt,
    MAX(source_timestamp) AS last_snapshot,
    COUNT(DISTINCT source_timestamp) AS snapshot_count,
    COUNT(*) AS joined_rows,
    SUM(products) AS quote_count,
    COUNTIF(products IS DISTINCT FROM product_count OR DATE(source_timestamp) != dt) AS mismatches
  FROM books FULL OUTER JOIN snapshots USING (dt, source_timestamp)
  GROUP BY dt
),
markers AS (
  SELECT dt, status, quotes, snapshots
  FROM {{ source('silver', 'publications') }}
  WHERE dt BETWEEN {{ first_day }} AND {{ run_day() }}
)
SELECT requested.dt, days.last_snapshot, days.mismatches, markers.status
FROM requested
LEFT JOIN days USING (dt)
LEFT JOIN markers USING (dt)
WHERE requested.dt >= CURRENT_DATE()
   OR days.last_snapshot IS NULL
   OR days.snapshot_count < 2
   OR days.joined_rows != days.snapshot_count
   OR days.mismatches > 0
   OR days.last_snapshot < CAST(requested.dt AS TIMESTAMP) + INTERVAL 1 DAY
      - INTERVAL {{ var('day_end_tolerance_seconds') }} SECOND
   OR (
     (requested.dt >= DATE '{{ var("silver_publications_from") }}' OR markers.dt IS NOT NULL)
     AND (markers.status IS DISTINCT FROM 'complete'
       OR markers.quotes IS DISTINCT FROM days.quote_count
       OR markers.snapshots IS DISTINCT FROM days.snapshot_count)
   )
