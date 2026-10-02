{{ config(severity='warn') }}
-- Hypixel publishes every 20 seconds, so a product sees at most 3 snapshots a minute. More
-- means the publication grid or the fetch phase has drifted (design doc 3.3.10).
SELECT product_id, bucket_start, sample_count
FROM {{ ref('gold_quote_candles_1m') }}
WHERE dt = {{ run_day() }}
  AND sample_count > 3
