SELECT
  snapshot_id,
  source_timestamp,
  product_count,
  gap_before_seconds,
  batch_date,
  dt
FROM {{ source('silver', 'snapshots') }}
