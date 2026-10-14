{#
    One-minute candles per product (design doc 3.3.5): OHLC of the best buy order and the best
    sell offer, the volume traded in the minute, and how many snapshots saw it. An empty side
    is skipped, so a side empty all minute is NULL, never 0. A crossed snapshot is a glitch,
    so it is left out of prices and counted. No VWAP: Hypixel publishes no trade prices, and
    weighting by top-of-book prices would claim more than is known.
#}
{{ config(partitions=[run_day()]) }}

WITH quotes AS (
  SELECT
    quote.product_id,
    quote.source_timestamp,
    TIMESTAMP_TRUNC(quote.source_timestamp, MINUTE) AS bucket_start,
    IF(quote.is_crossed, NULL, quote.best_buy_price) AS best_buy_price,
    IF(quote.is_crossed, NULL, quote.best_sell_price) AS best_sell_price,
    quote.is_crossed,
    volume.instant_buys,
    volume.instant_buys_basis,
    volume.instant_sells,
    volume.instant_sells_basis
  FROM {{ ref('stg_quotes') }} AS quote
  LEFT JOIN {{ ref('int_traded_volume') }} AS volume
    ON volume.product_id = quote.product_id
    AND volume.source_timestamp = quote.source_timestamp
    AND volume.dt = {{ run_day() }}
  WHERE quote.dt = {{ run_day() }}
),

market AS (
  SELECT
    TIMESTAMP_TRUNC(source_timestamp, MINUTE) AS bucket_start,
    COUNT(*) AS market_snapshot_count
  FROM {{ ref('stg_snapshots') }}
  WHERE dt = {{ run_day() }}
  GROUP BY bucket_start
)

SELECT
  quotes.product_id,
  quotes.bucket_start,
  ARRAY_AGG(quotes.best_buy_price IGNORE NULLS ORDER BY quotes.source_timestamp LIMIT 1)[SAFE_OFFSET(0)] AS best_buy_open,
  MAX(quotes.best_buy_price) AS best_buy_high,
  MIN(quotes.best_buy_price) AS best_buy_low,
  ARRAY_AGG(quotes.best_buy_price IGNORE NULLS ORDER BY quotes.source_timestamp DESC LIMIT 1)[SAFE_OFFSET(0)] AS best_buy_close,
  ARRAY_AGG(quotes.best_sell_price IGNORE NULLS ORDER BY quotes.source_timestamp LIMIT 1)[SAFE_OFFSET(0)] AS best_sell_open,
  MAX(quotes.best_sell_price) AS best_sell_high,
  MIN(quotes.best_sell_price) AS best_sell_low,
  ARRAY_AGG(quotes.best_sell_price IGNORE NULLS ORDER BY quotes.source_timestamp DESC LIMIT 1)[SAFE_OFFSET(0)] AS best_sell_close,
  COUNTIF(quotes.is_crossed) AS crossed_count,
  SUM(quotes.instant_buys) AS instant_buy_volume,
  {{ combined_volume_basis('quotes.instant_buys', 'quotes.instant_buys_basis') }} AS instant_buy_volume_basis,
  SUM(quotes.instant_sells) AS instant_sell_volume,
  {{ combined_volume_basis('quotes.instant_sells', 'quotes.instant_sells_basis') }} AS instant_sell_volume_basis,
  COUNT(*) AS sample_count,
  MAX(market.market_snapshot_count) AS market_snapshot_count,
  {{ run_day() }} AS dt
FROM quotes
LEFT JOIN market
  ON market.bucket_start = quotes.bucket_start
GROUP BY quotes.product_id, quotes.bucket_start
