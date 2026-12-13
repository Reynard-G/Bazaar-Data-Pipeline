-- Every Silver view must depend on all parents of quotes_day_is_complete.
-- depends_on: {{ source('silver', 'quotes') }}
-- depends_on: {{ source('silver', 'snapshots') }}
-- depends_on: {{ source('silver', 'publications') }}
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
