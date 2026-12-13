-- Every Silver view must depend on all parents of quotes_day_is_complete.
-- depends_on: {{ source('silver', 'quotes') }}
-- depends_on: {{ source('silver', 'snapshots') }}
-- depends_on: {{ source('silver', 'publications') }}
SELECT
  source_timestamp,
  election_year,
  role,
  candidate_key,
  candidate_name,
  perk_name,
  batch_date,
  dt
FROM {{ source('silver', 'election') }}
