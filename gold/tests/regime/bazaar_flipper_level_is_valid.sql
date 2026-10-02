-- The account's Bazaar Flipper level must be one the game has: 0 up to bazaar_flipper_max_level.
SELECT {{ var('bazaar_flipper_level') }} AS bazaar_flipper_level, value AS max_level
FROM {{ ref('trading_rules') }}
WHERE rule_name = 'bazaar_flipper_max_level'
  AND valid_to IS NULL
  AND ({{ var('bazaar_flipper_level') }} < 0 OR {{ var('bazaar_flipper_level') }} > CAST(value AS INT64))
