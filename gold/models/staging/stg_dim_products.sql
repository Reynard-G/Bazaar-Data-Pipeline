SELECT
  product_id,
  item_name,
  category,
  tier,
  npc_sell_price,
  is_bazaar_native,
  valid_from,
  valid_to,
  is_current,
  dt
FROM {{ source('silver', 'dim_products') }}
