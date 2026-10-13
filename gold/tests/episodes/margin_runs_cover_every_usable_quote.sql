-- Every usable quote of the day sits in one run. A snapshot outside every regime interval
-- drops out of the model's inner join and fails here, rather than reading as closed.
SELECT quotes.usable_quotes, runs.run_snapshots
FROM (
  SELECT COUNT(*) AS usable_quotes
  FROM {{ ref('stg_quotes') }}
  WHERE dt = {{ run_day() }}
    AND NOT is_crossed
) AS quotes
CROSS JOIN (
  SELECT SUM(snapshots) AS run_snapshots
  FROM {{ ref('int_margin_runs') }}
  WHERE dt = {{ run_day() }}
) AS runs
WHERE quotes.usable_quotes IS DISTINCT FROM runs.run_snapshots
