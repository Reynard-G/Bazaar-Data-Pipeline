{{ config(severity='warn') }}
-- Hypixel publishes every 20 seconds, so a minute holds at most 4 snapshots: 3 on the grid and
-- a late one from the previous minute's last publication. Since the 2026-09-22 restart that
-- publication is due at about :58.7, so a second's delay puts it in the next minute on most
-- days. More than 4 means a change of cadence or duplicate publications.
SELECT product_id, bucket_start, sample_count
FROM {{ ref('gold_quote_candles_1m') }}
WHERE dt = {{ run_day() }}
  AND sample_count > 4
