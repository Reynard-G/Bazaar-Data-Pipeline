-- Every Silver view must depend on all parents of quotes_day_is_complete.
-- depends_on: {{ source('silver', 'snapshots') }}
-- depends_on: {{ source('silver', 'publications') }}
SELECT
  source_timestamp,
  product_id,
  best_sell_price,
  best_sell_amount,
  best_sell_orders,
  best_buy_price,
  best_buy_amount,
  best_buy_orders,
  is_crossed,
  sell_levels_unordered_at,
  buy_levels_unordered_at,
  spread_raw,
  spread_pct,
  quick_buy_volume,
  quick_buy_orders,
  quick_buy_moving_week,
  quick_sell_volume,
  quick_sell_orders,
  quick_sell_moving_week,
  dt
FROM {{ source('silver', 'quotes') }}
