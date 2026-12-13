-- Every Silver view must depend on all parents of quotes_day_is_complete.
-- depends_on: {{ source('silver', 'quotes') }}
-- depends_on: {{ source('silver', 'publications') }}
SELECT
  snapshot_id,
  source_timestamp,
  product_count,
  gap_before_seconds,
  batch_date,
  dt
FROM {{ source('silver', 'snapshots') }}
