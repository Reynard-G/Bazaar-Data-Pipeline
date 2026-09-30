{{ config(enabled=target.name != 'prod') }}
-- Calls the deployed function, which the unit test cannot: proves the materialization made a
-- callable table function whose argument is as_of_time.
SELECT rows_returned, election_year
FROM (
  SELECT COUNT(*) AS rows_returned, MAX(election_year) AS election_year
  FROM {{ ref('table_function_probe') }}(TIMESTAMP '2026-09-20 12:00:00+00')
)
WHERE rows_returned != 1 OR election_year != 514
