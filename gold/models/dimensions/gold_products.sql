{#
    One row per product ever listed, with a display name for dashboards (design doc 3.4.1).
    Each product takes the attributes of the newest dim_products partition it appears in, so
    a rebuild on any day gives today's names. The 53% of products with no catalogue entry get
    a name derived from the ID (name_source = 'derived'), which can differ from the in-game
    name.
#}

WITH newest AS (
  SELECT
    product_id,
    -- Strips Minecraft formatting codes and Hypixel's colour placeholders, as in the catalogue
    -- names '§cRed Gift' and '%%red%%Volcanic Rock'.
    NULLIF(REGEXP_REPLACE(item_name, r'§.|%%[a-z_]+%%', ''), '') AS item_name,
    category,
    tier,
    npc_sell_price,
    is_bazaar_native,
    dt AS last_listed_day
  FROM {{ ref('stg_dim_products') }}
  -- silver refuses a read without a dt filter; this one keeps every partition.
  WHERE dt <= CURRENT_DATE()
  QUALIFY ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY dt DESC, valid_from DESC) = 1
),

id_parts AS (
  SELECT
    *,
    CAST(REGEXP_EXTRACT(product_id, r'^ENCHANTMENT_.*_(\d+)$') AS INT64) AS enchantment_level,
    CASE
      -- Ultimate enchantments drop the word in-game (Fatal Tempo, The One), except these two.
      WHEN STARTS_WITH(product_id, 'ENCHANTMENT_ULTIMATE_')
        AND NOT REGEXP_CONTAINS(product_id, r'^ENCHANTMENT_ULTIMATE_(WISE|JERRY)(_\d+)?$')
        THEN REGEXP_REPLACE(product_id, r'^ENCHANTMENT_ULTIMATE_|_\d+$', '')
      WHEN STARTS_WITH(product_id, 'ENCHANTMENT_') THEN REGEXP_REPLACE(product_id, r'^ENCHANTMENT_|_\d+$', '')
      WHEN STARTS_WITH(product_id, 'ESSENCE_') THEN REGEXP_REPLACE(product_id, r'^ESSENCE_', '')
      WHEN STARTS_WITH(product_id, 'SHARD_') THEN REGEXP_REPLACE(product_id, r'^SHARD_', '')
      ELSE product_id
    END AS name_words
  FROM newest
),

derived AS (
  SELECT
    *,
    REPLACE(REPLACE(INITCAP(REPLACE(name_words, '_', ' ')), ' Of ', ' of '), ' The ', ' the ') AS title,
    -- Up to XXXIX; a higher level keeps its digits.
    COALESCE(
      NULLIF(CONCAT(
        ['', 'X', 'XX', 'XXX'][SAFE_OFFSET(DIV(enchantment_level, 10))],
        ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX'][OFFSET(MOD(enchantment_level, 10))]
      ), ''),
      CAST(enchantment_level AS STRING)
    ) AS roman_level
  FROM id_parts
),

named AS (
  SELECT
    *,
    COALESCE(
      item_name,
      CASE
        WHEN enchantment_level IS NOT NULL THEN CONCAT(title, ' ', roman_level)
        WHEN STARTS_WITH(product_id, 'ESSENCE_') THEN CONCAT(title, ' Essence')
        WHEN STARTS_WITH(product_id, 'SHARD_') THEN CONCAT(title, ' Shard')
        ELSE title
      END
    ) AS base_name,
    IF(item_name IS NULL, 'derived', 'catalogue') AS name_source
  FROM derived
)

SELECT
  product_id,
  -- Two catalogue names cover two products each (Enchanted Hay Bale is ENCHANTED_HAY_BALE and
  -- ENCHANTED_HAY_BLOCK), so a shared name carries the ID to stay unique in a picker.
  IF(
    COUNT(*) OVER (PARTITION BY base_name) > 1,
    CONCAT(base_name, ' (', product_id, ')'),
    base_name
  ) AS display_name,
  name_source,
  category,
  tier,
  npc_sell_price,
  is_bazaar_native,
  last_listed_day
FROM named
