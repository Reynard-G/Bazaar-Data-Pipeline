-- A patch that changes a rule adds a row, and the rule's previous row must end exactly where
-- the new one begins: an overlap gives two values at once, and a gap leaves the rule, and so
-- the tax or cap built from it, undefined for that span.
SELECT rule_name, valid_from, valid_to, next_valid_from
FROM (
  SELECT
    rule_name,
    valid_from,
    valid_to,
    LEAD(valid_from) OVER (PARTITION BY rule_name ORDER BY valid_from) AS next_valid_from
  FROM {{ ref('trading_rules') }}
)
WHERE valid_from >= valid_to
  OR (next_valid_from IS NOT NULL AND (valid_to IS NULL OR valid_to != next_valid_from))
