-- Reconciliation (design doc 3.3.10): one flip at one past instant, computed by hand from
-- the quotes, the regime and the hourly table, against flip_mart_as_of. Every *_matches
-- column should read true. Choose an instant outside the day's first hour whose episode
-- opened that day with no collection gap since, so the day's quotes alone place its start.
-- Run: bq query --location=us-central1 --use_legacy_sql=false < analysis/flip_reconciliation.sql
DECLARE product STRING DEFAULT 'SUMMONING_EYE';
DECLARE t TIMESTAMP DEFAULT TIMESTAMP '2026-10-04 12:00:00+00';

WITH quotes AS (
  SELECT
    quote.source_timestamp,
    quote.best_buy_price,
    quote.best_sell_price * (1 - regime.bazaar_tax_rate) - quote.best_buy_price AS net_margin_coins
  FROM `staging.stg_quotes` AS quote
  JOIN `gold.int_trading_regime` AS regime
    ON regime.valid_from <= quote.source_timestamp
    AND (regime.valid_to IS NULL OR quote.source_timestamp < regime.valid_to)
  WHERE quote.dt = DATE(t)
    AND quote.product_id = product
    AND quote.source_timestamp <= t
    AND NOT quote.is_crossed
),

book AS (
  SELECT * FROM quotes ORDER BY source_timestamp DESC LIMIT 1
),

opened AS (
  SELECT MIN(source_timestamp) AS started_at
  FROM quotes
  WHERE source_timestamp > (
    SELECT MAX(source_timestamp) FROM quotes WHERE net_margin_coins IS NULL OR net_margin_coins <= 0
  )
),

demand AS (
  SELECT LEAST(instant_buys_7d, instant_sells_7d) / 168 AS per_hour
  FROM `gold.gold_product_hourly`
  WHERE dt = DATE(t)
    AND product_id = product
    AND hour_start = TIMESTAMP_SUB(TIMESTAMP_TRUNC(t, HOUR), INTERVAL 1 HOUR)
),

by_hand AS (
  SELECT
    book.source_timestamp AS quoted_at,
    book.net_margin_coins,
    book.net_margin_coins * LEAST(demand.per_hour, 71680) AS margin_coins_per_hour,
    TIMESTAMP_DIFF(t, opened.started_at, MILLISECOND) / 1000 AS elapsed_seconds
  FROM book, demand, opened
),

mart AS (
  SELECT * FROM `gold.flip_mart_as_of`(t) WHERE product_id = product
)

SELECT
  by_hand.quoted_at = mart.quoted_at AS quoted_at_matches,
  by_hand.net_margin_coins = mart.net_margin_coins AS margin_matches,
  by_hand.margin_coins_per_hour = mart.margin_coins_per_hour AS coins_per_hour_matches,
  by_hand.elapsed_seconds = mart.elapsed_seconds AS elapsed_matches,
  by_hand.*,
  mart.rank,
  mart.chance_to_reach_180s
FROM by_hand
CROSS JOIN mart
