{#
    One row per silver build, from the line silver logs at the end (silver/job.py,
    completion_record), exported by sink bazaar-fetch-log since 2026-10-14. dt is the silver
    day built, not the day it was logged; a day built twice has two rows.
#}
SELECT
  timestamp AS built_at,
  jsonPayload.elapsed_seconds AS elapsed_seconds,
  jsonPayload.memory_peak_gib AS memory_peak_gib,
  jsonPayload.memory_limit_gib AS memory_limit_gib,
  CAST(jsonPayload.quotes AS INT64) AS quotes,
  CAST(jsonPayload.snapshots AS INT64) AS snapshots,
  CAST(jsonPayload.dim_products AS INT64) AS products,
  CAST(jsonPayload.exceptions AS INT64) AS exceptions,
  CAST(jsonPayload.rejects AS INT64) AS rejects,
  CAST(jsonPayload.`date` AS DATE) AS dt
FROM {{ source('ops', 'run_googleapis_com_stdout') }}
WHERE resource.type = 'cloud_run_job'
  AND resource.labels.job_name = 'bazaar-silver'
  AND jsonPayload.message = 'silver build complete'
