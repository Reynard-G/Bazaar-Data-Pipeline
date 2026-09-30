-- The seed ends exactly at the first stored election payload, where observed payloads take
-- over, so the regime has neither a gap nor an overlap there.
SELECT seed.valid_to, first_payload.source_timestamp
FROM (SELECT MAX(valid_to) AS valid_to FROM {{ ref('mayor_terms_before_collection') }}) AS seed
CROSS JOIN (
  SELECT MIN(source_timestamp) AS source_timestamp
  FROM {{ source('silver', 'election') }}
  WHERE dt = DATE '2026-09-27'
) AS first_payload
WHERE first_payload.source_timestamp IS NULL
  OR seed.valid_to != first_payload.source_timestamp
