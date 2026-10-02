-- Regime intervals are not split at rule dates, so a tax or NPC-limit rule that starts or
-- ends strictly inside an interval would be applied to all of it. If a patch ever does that,
-- this fails, and the regime must split there.
WITH rule_changes AS (
  SELECT rule_name, TIMESTAMP(valid_from) AS changed_at
  FROM {{ ref('trading_rules') }}
  WHERE rule_name IN ('bazaar_tax_rate', 'bazaar_flipper_tax_reduction_per_level', 'npc_buy_limit_per_item_per_merchant')
  UNION ALL
  SELECT rule_name, TIMESTAMP(valid_to) AS changed_at
  FROM {{ ref('trading_rules') }}
  WHERE valid_to IS NOT NULL
    AND rule_name IN ('bazaar_tax_rate', 'bazaar_flipper_tax_reduction_per_level', 'npc_buy_limit_per_item_per_merchant')
)
SELECT regime.valid_from, regime.valid_to, rule_changes.rule_name, rule_changes.changed_at
FROM {{ ref('int_trading_regime') }} AS regime
CROSS JOIN rule_changes
WHERE rule_changes.changed_at > regime.valid_from
  AND (regime.valid_to IS NULL OR rule_changes.changed_at < regime.valid_to)
