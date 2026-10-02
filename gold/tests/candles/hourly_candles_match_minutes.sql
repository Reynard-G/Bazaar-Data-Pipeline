-- Every hour holds exactly its minutes' samples and volumes.
WITH minutes AS (
  SELECT
    product_id,
    TIMESTAMP_TRUNC(bucket_start, HOUR) AS bucket_start,
    SUM(sample_count) AS sample_count,
    SUM(instant_buy_volume) AS instant_buy_volume,
    SUM(instant_sell_volume) AS instant_sell_volume
  FROM {{ ref('gold_quote_candles_1m') }}
  WHERE dt = {{ run_day() }}
  GROUP BY product_id, bucket_start
),
hours AS (
  SELECT product_id, bucket_start, sample_count, instant_buy_volume, instant_sell_volume
  FROM {{ ref('gold_quote_candles_1h') }}
  WHERE dt = {{ run_day() }}
)
SELECT product_id, bucket_start
FROM minutes
FULL OUTER JOIN hours USING (product_id, bucket_start)
WHERE minutes.sample_count IS DISTINCT FROM hours.sample_count
  OR minutes.instant_buy_volume IS DISTINCT FROM hours.instant_buy_volume
  OR minutes.instant_sell_volume IS DISTINCT FROM hours.instant_sell_volume
