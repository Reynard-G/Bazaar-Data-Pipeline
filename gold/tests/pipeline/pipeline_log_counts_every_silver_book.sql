{{ config(severity='warn') }}
-- A missing fetch log understates coverage even though Silver holds the book.
SELECT source_timestamp
FROM {{ ref('stg_snapshots') }}
WHERE dt = {{ run_day() }}
  AND {{ run_day() }} >= DATE '{{ var("fetch_log_first_day") }}'
EXCEPT DISTINCT
SELECT last_updated_at AS source_timestamp
FROM {{ ref('stg_fetch_log') }}
WHERE source = 'bazaar'
  AND dt BETWEEN {{ run_day() }} AND {{ run_day() }} + 1
  AND DATE(last_updated_at) = {{ run_day() }}
  AND outcome IN ('stored', 'duplicate')
  AND {{ run_day() }} >= DATE '{{ var("fetch_log_first_day") }}'
