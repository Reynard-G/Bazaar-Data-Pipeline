-- Every day holds exactly its minutes' samples and volumes.
WITH minutes AS (
  SELECT
    product_id,
    SUM(sample_count) AS sample_count,
    SUM(instant_buy_volume) AS instant_buy_volume,
    SUM(instant_sell_volume) AS instant_sell_volume
  FROM {{ ref('gold_quote_candles_1m') }}
  WHERE dt = {{ run_day() }}
  GROUP BY product_id
),
days AS (
  SELECT product_id, sample_count, instant_buy_volume, instant_sell_volume
  FROM {{ ref('gold_quote_candles_1d') }}
  WHERE dt = {{ run_day() }}
)
SELECT product_id
FROM minutes
FULL OUTER JOIN days USING (product_id)
WHERE minutes.sample_count IS DISTINCT FROM days.sample_count
  OR minutes.instant_buy_volume IS DISTINCT FROM days.instant_buy_volume
  OR minutes.instant_sell_volume IS DISTINCT FROM days.instant_sell_volume
