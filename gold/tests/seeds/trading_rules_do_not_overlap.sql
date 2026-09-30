-- A patch that changes a rule adds a row; the rule's previous row must end where it begins.
SELECT earlier.rule_name, earlier.valid_from, later.valid_from AS later_valid_from
FROM {{ ref('trading_rules') }} AS earlier
JOIN {{ ref('trading_rules') }} AS later
  ON earlier.rule_name = later.rule_name
  AND earlier.valid_from < later.valid_from
WHERE earlier.valid_to IS NULL
  OR earlier.valid_to > later.valid_from
