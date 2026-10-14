{{ config(severity='warn') }}
-- A term change the calendar did not place, such as a Dante-style break in the pattern
-- (ADR-026). A perk swap within one election year, as Jerry's Perkpocalypse makes, is not one.
SELECT valid_from, election_year, previous_election_year
FROM (
  SELECT
    valid_from,
    election_year,
    boundary_source,
    LAG(election_year) OVER (ORDER BY valid_from) AS previous_election_year
  FROM {{ ref('dim_trading_regime') }}
)
WHERE boundary_source = 'observed'
  AND election_year != previous_election_year
