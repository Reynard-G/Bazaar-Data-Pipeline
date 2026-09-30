-- Terms must tile time: each ends where the next begins, and none is empty.
SELECT election_year, valid_from, valid_to, next_valid_from
FROM (
  SELECT
    election_year,
    valid_from,
    valid_to,
    LEAD(valid_from) OVER (ORDER BY valid_from) AS next_valid_from
  FROM {{ ref('mayor_terms_before_collection') }}
)
WHERE valid_from >= valid_to
  OR next_valid_from != valid_to
