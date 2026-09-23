-- Snapshot completeness from the collector's fetch log, one row per UTC day plus a total.
--
-- Hypixel publishes a book every 20 seconds, so a complete day holds 4,320. A snapshot
-- counts as captured when any run logged its lastUpdated as stored or duplicate: a write
-- whose response was lost retries into a 412 and reports duplicate although the object
-- exists, so counting stored alone would undercount.
--
-- Every missing snapshot is attributed to one cause, from what the runs between its due
-- time and the next snapshot's saw, in this order of precedence:
--   source_unavailable  a fetch failed with an HTTP or network error
--   published_late      a fetch succeeded but was served the previous book
--   sink_failed         a fetch succeeded but the write failed
--   no_fetch            no run fetched in the slot: a dispatch or collector failure
-- Only no_fetch and sink_failed are the collector's own, which is what
-- collector_availability_pct measures. coverage_pct is the definition-of-done metric.
--
-- Run with the project as default, so no project ID lives in this file:
--   bq query --use_legacy_sql=false --project_id=PROJECT < analysis/completeness.sql

DECLARE first_day DATE DEFAULT DATE '2026-09-19';
DECLARE last_day DATE DEFAULT DATE_SUB(CURRENT_DATE('UTC'), INTERVAL 1 DAY);

WITH runs AS (
  SELECT
    jsonPayload.outcome AS outcome,
    UNIX_MILLIS(TIMESTAMP(jsonPayload.fetched_at)) AS fetched_ms,
    CAST(jsonPayload.last_updated_ms AS INT64) AS last_updated_ms
  FROM ops.run_googleapis_com_stdout
  WHERE jsonPayload.source = 'bazaar'
    -- A day of margin either side, so a gap spanning midnight is measured in full.
    AND timestamp >= TIMESTAMP(DATE_SUB(first_day, INTERVAL 1 DAY))
    AND timestamp < TIMESTAMP(DATE_ADD(last_day, INTERVAL 2 DAY))
),

captured AS (
  SELECT DISTINCT last_updated_ms
  FROM runs
  WHERE outcome IN ('stored', 'duplicate')
),

missing AS (
  -- A gap of k x 20 s hides k - 1 snapshots, each expected 20 s after the one before.
  -- Anything under 30 s is publication jitter, not a missed book.
  SELECT last_updated_ms + step * 20000 AS expected_ms
  FROM (
    SELECT
      last_updated_ms,
      LEAD(last_updated_ms) OVER (ORDER BY last_updated_ms) - last_updated_ms AS gap_ms
    FROM captured
  ),
  UNNEST(GENERATE_ARRAY(1, CAST(ROUND(gap_ms / 20000) AS INT64) - 1)) AS step
  WHERE gap_ms > 30000
),

attributed AS (
  -- The fetch meant to catch a book is whichever ran after it was due and before the next
  -- one was. Pairing by a fixed slot instead assumed books publish about 1 s past each 20 s
  -- boundary, which stopped holding during the 2026-09-22 outage when publication moved to
  -- about 18.7 s. BigQuery refuses an outer join on inequalities alone, so each book is
  -- offered the two 20 s buckets its window spans and the window itself filters them.
  SELECT
    missing.expected_ms,
    CASE
      WHEN COUNTIF(runs.outcome IN ('http_error', 'network_error')) > 0 THEN 'source_unavailable'
      WHEN COUNTIF(runs.outcome IN ('stored', 'duplicate')
                   AND runs.last_updated_ms < missing.expected_ms - 10000) > 0 THEN 'published_late'
      WHEN COUNTIF(runs.outcome = 'sink_error') > 0 THEN 'sink_failed'
      WHEN COUNT(runs.outcome) = 0 THEN 'no_fetch'
      ELSE 'unexplained'
    END AS cause
  FROM missing
  CROSS JOIN UNNEST([DIV(missing.expected_ms, 20000), DIV(missing.expected_ms, 20000) + 1]) AS bucket
  LEFT JOIN runs
    ON DIV(runs.fetched_ms, 20000) = bucket
    AND runs.fetched_ms >= missing.expected_ms
    AND runs.fetched_ms < missing.expected_ms + 20000
  GROUP BY missing.expected_ms
),

snapshots AS (
  SELECT DATE(TIMESTAMP_MILLIS(last_updated_ms)) AS day, 'captured' AS kind FROM captured
  UNION ALL
  SELECT DATE(TIMESTAMP_MILLIS(expected_ms)), cause FROM attributed
)

SELECT
  day,
  4320 * COUNT(DISTINCT day) AS expected,
  COUNTIF(kind = 'captured') AS captured,
  ROUND(100 * COUNTIF(kind = 'captured') / (4320 * COUNT(DISTINCT day)), 2) AS coverage_pct,
  COUNTIF(kind = 'source_unavailable') AS source_unavailable,
  COUNTIF(kind = 'published_late') AS published_late,
  COUNTIF(kind = 'sink_failed') AS sink_failed,
  COUNTIF(kind = 'no_fetch') AS no_fetch,
  COUNTIF(kind = 'unexplained') AS unexplained,
  ROUND(100 * (1 - COUNTIF(kind IN ('no_fetch', 'sink_failed')) / (4320 * COUNT(DISTINCT day))), 3)
    AS collector_availability_pct,
  -- Should be zero. Anything else means a miss fell outside a gap between two captures,
  -- such as the collector being down across the start or end of the window.
  4320 * COUNT(DISTINCT day) - COUNT(*) AS unaccounted
FROM snapshots
WHERE day BETWEEN first_day AND last_day
GROUP BY ROLLUP(day)
ORDER BY day IS NULL, day
