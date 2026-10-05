{{ config(severity='warn') }}
-- Hypixel publishes every 20 seconds, so a minute holds at most 4 snapshots: 3 on the grid and
-- a late one from the previous minute's last publication. Every Hypixel restart moves the
-- grid; while it sat at about :58.7 (2026-09-22 to 10-02), a second's delay put that
-- publication in the next minute on most days. More than 4 means a change of cadence or
-- duplicate publications.
SELECT product_id, bucket_start, sample_count
FROM {{ ref('gold_quote_candles_1m') }}
WHERE dt = {{ run_day() }}
  AND sample_count > 4
