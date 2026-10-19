{#
    Every book Hypixel published on the day built that the lake does not hold, with its
    cause: the logic of analysis/completeness.sql, retired 2026-10-19 after this matched it
    on all 30 days of the first SLO window. A capture is a bazaar run logged stored or
    duplicate. A gap of more than 30 s between consecutive captures hides a book every 20 s;
    less is publication jitter. Captures are read from the day before to the day after, so a
    gap across midnight is measured whole.
#}
{{ config(partitions=[run_day()]) }}

WITH runs AS (
  SELECT
    outcome,
    UNIX_MILLIS(fetched_at) AS fetched_ms,
    UNIX_MILLIS(last_updated_at) AS last_updated_ms
  FROM {{ ref('stg_fetch_log') }}
  WHERE source = 'bazaar'
    AND dt BETWEEN DATE_SUB({{ run_day() }}, INTERVAL 1 DAY) AND DATE_ADD({{ run_day() }}, INTERVAL 1 DAY)
),

captures AS (
  SELECT
    last_updated_ms,
    LEAD(last_updated_ms) OVER (ORDER BY last_updated_ms) - last_updated_ms AS gap_ms
  FROM (SELECT DISTINCT last_updated_ms FROM runs WHERE outcome IN ('stored', 'duplicate'))
),

missing AS (
  SELECT last_updated_ms + step * 20000 AS expected_ms
  FROM captures,
  UNNEST(GENERATE_ARRAY(
    1,
    IF(
      gap_ms IS NULL,
      -- Nothing captured since, at build time: the books due up to midnight are missing.
      DIV(UNIX_MILLIS(TIMESTAMP(DATE_ADD({{ run_day() }}, INTERVAL 1 DAY))) - 1 - last_updated_ms, 20000),
      CAST(ROUND(gap_ms / 20000) AS INT64) - 1
    )
  )) AS step
  WHERE gap_ms IS NULL OR gap_ms > 30000
),

attributed AS (
  -- BigQuery refuses an outer join on inequalities alone, so each book is offered the two
  -- 20 s buckets its window spans and the window itself filters them.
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
  WHERE DATE(TIMESTAMP_MILLIS(missing.expected_ms)) = {{ run_day() }}
  GROUP BY missing.expected_ms
)

SELECT
  TIMESTAMP_MILLIS(expected_ms) AS expected_at,
  cause,
  {{ run_day() }} AS dt
FROM attributed
-- A day before the fetch log's first whole day cannot be measured.
WHERE {{ run_day() }} >= DATE '{{ var("fetch_log_first_day") }}'
