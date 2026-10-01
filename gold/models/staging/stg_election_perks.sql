-- depends_on: {{ source('silver', 'quotes') }}
-- Hangs this view below the day gate on silver.quotes (tests/silver/quotes_day_is_complete.sql),
-- so a day silver has not finished skips it as well. A second parent on the gate test itself
-- would not work: dbt skips only nodes downstream of every parent of a failed test.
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
