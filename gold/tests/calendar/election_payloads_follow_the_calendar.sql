{{ config(severity='warn') }}
-- A payload outside its election's term, allowing calendar_tolerance_seconds for the resource
-- to catch up after a change. A Dante-style break in the pattern shows up here first (ADR-026).
SELECT source_timestamp, role, election_year
FROM {{ ref('stg_election_perks') }}
WHERE dt = {{ run_day() }}
  AND election_year IS NOT NULL
  AND (
    source_timestamp < {{ skyblock_term_start('election_year') }}
    OR source_timestamp >= TIMESTAMP_ADD(
      {{ skyblock_term_start('election_year + 1') }},
      INTERVAL {{ var('calendar_tolerance_seconds') }} SECOND
    )
  )
