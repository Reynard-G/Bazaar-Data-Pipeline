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
