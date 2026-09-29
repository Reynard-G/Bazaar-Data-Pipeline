-- Weekly-total roll-offs over one frozen day of silver quotes: for each snapshot, how many
-- products' weekly totals fell since the previous snapshot. A fall can only come from old
-- volume leaving the week, so these snapshots mark the windows in which a snapshot-to-
-- snapshot change understates the volume traded (design doc ADR-023).
--
-- Run against a temporary external table named q over one day, for example:
--   bq mkdef --source_format=PARQUET "gs://<lake>/silver/quotes/dt=2026-09-21/*.parquet" > q.json
--   bq query --use_legacy_sql=false --format=csv --max_rows=5000 \
--     --external_table_definition=q::q.json < analysis/rolloff_windows.sql
-- The query goes in on stdin: passed as an argument, its leading comment reads as a flag.
WITH steps AS (
  SELECT
    source_timestamp,
    quick_buy_moving_week - LAG(quick_buy_moving_week) OVER by_product AS buy_change,
    quick_sell_moving_week - LAG(quick_sell_moving_week) OVER by_product AS sell_change
  FROM q
  WINDOW by_product AS (PARTITION BY product_id ORDER BY source_timestamp)
)
SELECT
  source_timestamp,
  COUNTIF(buy_change < 0) AS buy_falls,
  COUNTIF(sell_change < 0) AS sell_falls
FROM steps
GROUP BY source_timestamp
HAVING buy_falls > 0 OR sell_falls > 0
ORDER BY source_timestamp
