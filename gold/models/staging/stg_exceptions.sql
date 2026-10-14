-- depends_on: {{ source('silver', 'quotes') }}
-- Hangs this view below the day gate on silver.quotes, as stg_snapshots does.
SELECT
  product_id,
  exception_type,
  batch_date,
  dt
FROM {{ source('silver', 'exceptions') }}
