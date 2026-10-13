{#
    The trading regime as intervals [valid_from, valid_to): who holds office, the perks in
    force, and their effect on the Bazaar tax and the NPC buy limit (design doc 3.3.4,
    ADR-026). valid_to is NULL for the interval still in force.

    Rebuilt whole on every run from every stored election payload, so rebuilding an old day
    leaves the table current. The tax in force at an instant is a fact of that instant, so a
    payload stored later may sharpen a past interval. The payloads decide the state. The
    calendar only places a term change that two payloads bracket, and predicts the next term
    when its start falls after the last payload, until a payload shows who holds it. The seed
    covers the time before the first stored payload.
#}
{% set day_end = 'TIMESTAMP(DATE_ADD(' ~ run_day() ~ ', INTERVAL 1 DAY))' %}

WITH payload_perks AS (
  SELECT
    perks.source_timestamp,
    perks.election_year,
    perks.role,
    perks.candidate_name,
    perks.perk_name,
    effects.bazaar_tax_multiplier,
    effects.npc_buy_limit_multiplier,
    -- A role holding no perks has one NULL perk, which is fully known. Any other perk counts
    -- as reviewed only when the seed states a multiplier for it.
    perks.perk_name IS NULL OR effects.bazaar_tax_multiplier IS NOT NULL AS tax_reviewed,
    perks.perk_name IS NULL OR effects.npc_buy_limit_multiplier IS NOT NULL AS npc_reviewed
  FROM {{ ref('stg_election_perks') }} AS perks
  LEFT JOIN {{ ref('perk_effects') }} AS effects
    ON perks.perk_name = effects.perk_name
  -- Every stored payload. Silver refuses a read without a filter on dt.
  WHERE perks.dt <= CURRENT_DATE()
),

payload_states AS (
  SELECT
    source_timestamp,
    MAX(election_year) AS election_year,
    MAX(IF(role = 'MAYOR', candidate_name, NULL)) AS mayor_name,
    MAX(IF(role = 'MINISTER', candidate_name, NULL)) AS minister_name,
    COALESCE(STRING_AGG(CONCAT(role, ': ', perk_name), ', ' ORDER BY role, perk_name), '') AS perks,
    -- BigQuery has no product aggregate. The multipliers are small whole numbers, so the
    -- rounded exponent of the summed logarithms is exact. Zero has no logarithm: it is summed
    -- as 1 and then zeroes the product (Technoblade's Anarchy removed the tax).
    IF(
      LOGICAL_OR(bazaar_tax_multiplier = 0), 0,
      ROUND(EXP(SUM(LN(COALESCE(NULLIF(bazaar_tax_multiplier, 0), 1)))), 6)
    ) AS bazaar_tax_multiplier,
    IF(
      LOGICAL_OR(npc_buy_limit_multiplier = 0), 0,
      ROUND(EXP(SUM(LN(COALESCE(NULLIF(npc_buy_limit_multiplier, 0), 1)))), 6)
    ) AS npc_buy_limit_multiplier,
    IF(LOGICAL_AND(tax_reviewed), 'reviewed', 'assumed_base') AS tax_basis,
    IF(LOGICAL_AND(npc_reviewed), 'reviewed', 'assumed_base') AS npc_limit_basis
  FROM payload_perks
  GROUP BY source_timestamp
),

-- The regime runs to the end of the day built, or of the latest payload's day if that is
-- later, so rebuilding an old day keeps the latest term's prediction.
horizon AS (
  SELECT
    GREATEST(
      {{ day_end }},
      COALESCE(TIMESTAMP(DATE_ADD(DATE(MAX(source_timestamp)), INTERVAL 1 DAY)), {{ day_end }})
    ) AS ends_at
  FROM payload_states
),

keyed_states AS (
  SELECT
    *,
    TO_JSON_STRING(STRUCT(election_year, mayor_name, minister_name, perks)) AS state_key
  FROM payload_states
),

changes AS (
  SELECT
    *,
    LAG(state_key) OVER by_time AS previous_state_key,
    LAG(source_timestamp) OVER by_time AS previous_payload_at,
    LAG(election_year) OVER by_time AS previous_election_year
  FROM keyed_states
  WINDOW by_time AS (ORDER BY source_timestamp)
),

island_starts AS (
  SELECT
    *,
    previous_state_key IS NULL OR state_key != previous_state_key AS starts_island
  FROM changes
),

islands AS (
  SELECT
    *,
    COUNTIF(starts_island) OVER (ORDER BY source_timestamp) AS island
  FROM island_starts
),

observed_states AS (
  SELECT
    island,
    MIN(source_timestamp) AS first_seen_at,
    MAX(source_timestamp) AS last_seen_at,
    -- Read from the island's first payload. Not MIN_BY: it skips NULLs, and the very first
    -- payload's previous one is NULL.
    MAX(IF(starts_island, previous_payload_at, NULL)) AS previous_seen_at,
    MAX(IF(starts_island, previous_election_year, NULL)) AS previous_election_year,
    MAX(election_year) AS election_year,
    MAX(mayor_name) AS mayor_name,
    MAX(minister_name) AS minister_name,
    MAX(perks) AS perks,
    MAX(bazaar_tax_multiplier) AS bazaar_tax_multiplier,
    MAX(npc_buy_limit_multiplier) AS npc_buy_limit_multiplier,
    MAX(tax_basis) AS tax_basis,
    MAX(npc_limit_basis) AS npc_limit_basis
  FROM islands
  GROUP BY island
),

observed_boundaries AS (
  SELECT
    *,
    previous_seen_at IS NOT NULL
      AND election_year = previous_election_year + 1
      AND {{ skyblock_term_start('election_year') }} > previous_seen_at
      AND {{ skyblock_term_start('election_year') }} <= first_seen_at AS is_term_start_on_calendar
  FROM observed_states
),

segments AS (
  SELECT
    IF(is_term_start_on_calendar, {{ skyblock_term_start('election_year') }}, first_seen_at) AS valid_from,
    election_year,
    mayor_name,
    minister_name,
    perks,
    bazaar_tax_multiplier,
    npc_buy_limit_multiplier,
    tax_basis,
    npc_limit_basis,
    'observed' AS state_source,
    CASE
      WHEN previous_seen_at IS NULL THEN 'collection_start'
      WHEN is_term_start_on_calendar THEN 'calendar'
      ELSE 'observed'
    END AS boundary_source,
    CASE
      WHEN previous_seen_at IS NULL THEN NULL
      WHEN is_term_start_on_calendar THEN 0.0
      ELSE TIMESTAMP_DIFF(first_seen_at, previous_seen_at, MILLISECOND) / 1000
    END AS boundary_uncertainty_seconds
  FROM observed_boundaries

  UNION ALL

  SELECT
    valid_from,
    election_year,
    mayor_name,
    minister_name,
    CAST(NULL AS STRING) AS perks,
    bazaar_tax_multiplier,
    npc_buy_limit_multiplier,
    tax_basis,
    npc_limit_basis,
    'seed' AS state_source,
    boundary_source,
    IF(boundary_source = 'calendar', 0.0, NULL) AS boundary_uncertainty_seconds
  FROM {{ ref('mayor_terms_before_collection') }}
  WHERE valid_from < (SELECT ends_at FROM horizon)

  UNION ALL

  SELECT
    {{ skyblock_term_start('election_year + 1') }} AS valid_from,
    election_year + 1 AS election_year,
    CAST(NULL AS STRING) AS mayor_name,
    CAST(NULL AS STRING) AS minister_name,
    CAST(NULL AS STRING) AS perks,
    1.0 AS bazaar_tax_multiplier,
    1.0 AS npc_buy_limit_multiplier,
    'assumed_base' AS tax_basis,
    'assumed_base' AS npc_limit_basis,
    'predicted' AS state_source,
    'calendar' AS boundary_source,
    0.0 AS boundary_uncertainty_seconds
  FROM (SELECT * FROM observed_states ORDER BY first_seen_at DESC LIMIT 1)
  WHERE {{ skyblock_term_start('election_year + 1') }} > last_seen_at
    AND {{ skyblock_term_start('election_year + 1') }} < (SELECT ends_at FROM horizon)
),

intervals AS (
  SELECT
    *,
    LEAD(valid_from) OVER (ORDER BY valid_from) AS valid_to
  FROM segments
)

SELECT
  regime.valid_from,
  regime.valid_to,
  regime.election_year,
  regime.mayor_name,
  regime.minister_name,
  regime.perks,
  regime.bazaar_tax_multiplier,
  ROUND(
    (
      {{ trading_rule('bazaar_tax_rate', 'DATE(regime.valid_from)') }}
      - {{ trading_rule('bazaar_flipper_tax_reduction_per_level', 'DATE(regime.valid_from)') }}
        * {{ var('bazaar_flipper_level') }}
    ) * regime.bazaar_tax_multiplier,
    9
  ) AS bazaar_tax_rate,
  regime.tax_basis,
  regime.npc_buy_limit_multiplier,
  CAST(ROUND(
    {{ trading_rule('npc_buy_limit_per_item_per_merchant', 'DATE(regime.valid_from)') }}
    * regime.npc_buy_limit_multiplier
  ) AS INT64) AS npc_buy_limit_per_merchant,
  regime.npc_limit_basis,
  regime.state_source,
  regime.boundary_source,
  regime.boundary_uncertainty_seconds
FROM intervals AS regime
