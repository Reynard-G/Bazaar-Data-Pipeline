-- Each side's low is the bottom of its range and its high the top, so open and close lie
-- between them.
SELECT product_id, bucket_start
FROM {{ ref('gold_quote_candles_1m') }}
WHERE dt = {{ run_day() }}
  AND (
    best_buy_low > LEAST(best_buy_open, best_buy_close)
    OR best_buy_high < GREATEST(best_buy_open, best_buy_close)
    OR best_sell_low > LEAST(best_sell_open, best_sell_close)
    OR best_sell_high < GREATEST(best_sell_open, best_sell_close)
  )
