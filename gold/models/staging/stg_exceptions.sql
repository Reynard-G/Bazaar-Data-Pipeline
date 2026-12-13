-- Every Silver view must depend on all parents of quotes_day_is_complete.
-- depends_on: {{ source('silver', 'quotes') }}
-- depends_on: {{ source('silver', 'snapshots') }}
-- depends_on: {{ source('silver', 'publications') }}
SELECT
  product_id,
  exception_type,
  batch_date,
  dt
FROM {{ source('silver', 'exceptions') }}
