-- The last price of each item in the 24 hours before noon UTC, and the trades in them.
WITH noons AS (
  SELECT
    product_id,
    DATE(TIMESTAMP_ADD(bucket_start, INTERVAL 12 HOUR)) AS day,
    ARRAY_AGG(best_buy_close IGNORE NULLS ORDER BY bucket_start DESC LIMIT 1)[SAFE_OFFSET(0)] AS buy_order,
    ARRAY_AGG(best_sell_close IGNORE NULLS ORDER BY bucket_start DESC LIMIT 1)[SAFE_OFFSET(0)] AS sell_offer,
    SUM(instant_sell_volume) AS sold,
    SUM(instant_buy_volume) AS bought
  FROM gold.fct_quote_candles_1h
  WHERE dt BETWEEN DATE_SUB(@last_day, INTERVAL 90 DAY) AND @last_day
  GROUP BY product_id, day
)

SELECT noons.*, products.display_name
FROM noons
JOIN gold.dim_products AS products USING (product_id)
WHERE day BETWEEN DATE_SUB(@last_day, INTERVAL 89 DAY) AND @last_day
