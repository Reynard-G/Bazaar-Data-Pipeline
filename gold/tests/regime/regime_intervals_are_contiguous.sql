-- The regime must tile time: each interval ends where the next begins, none is empty, and
-- only the last is open, so an instant joins to exactly one interval.
SELECT valid_from, valid_to, next_valid_from
FROM (
  SELECT
    valid_from,
    valid_to,
    LEAD(valid_from) OVER (ORDER BY valid_from) AS next_valid_from
  FROM {{ ref('int_trading_regime') }}
)
WHERE valid_from >= valid_to
  OR (next_valid_from IS NULL AND valid_to IS NOT NULL)
  OR (next_valid_from IS NOT NULL AND (valid_to IS NULL OR valid_to != next_valid_from))
