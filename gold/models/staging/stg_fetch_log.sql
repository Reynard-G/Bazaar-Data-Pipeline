{#
    One row per collector run, from the fetch log. The sink also carries silver's build line
    since 2026-10-14, so only the collector's lines are kept. dt is the log entry's day.
#}
SELECT
  jsonPayload.run_id AS run_id,
  jsonPayload.source AS source,
  jsonPayload.outcome AS outcome,
  TIMESTAMP(jsonPayload.fetched_at) AS fetched_at,
  TIMESTAMP_MILLIS(CAST(jsonPayload.last_updated_ms AS INT64)) AS last_updated_at,
  CAST(jsonPayload.http_status AS INT64) AS http_status,
  CAST(jsonPayload.attempt AS INT64) AS attempt,
  jsonPayload.source_lag_ms AS source_lag_ms,
  jsonPayload.latency_ms AS latency_ms,
  jsonPayload.error AS error,
  DATE(timestamp) AS dt
FROM {{ source('ops', 'run_googleapis_com_stdout') }}
WHERE resource.type = 'cloud_run_revision'
  AND resource.labels.service_name = 'bazaar-collector'
  AND jsonPayload.run_id != ''
