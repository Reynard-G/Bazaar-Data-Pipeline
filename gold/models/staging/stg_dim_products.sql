-- depends_on: {{ source('silver', 'quotes') }}
-- Hangs this view below the day gate on silver.quotes (tests/silver/quotes_day_is_complete.sql),
-- so a day silver has not finished skips it as well. A second parent on the gate test itself
-- would not work: dbt skips only nodes downstream of every parent of a failed test.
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
