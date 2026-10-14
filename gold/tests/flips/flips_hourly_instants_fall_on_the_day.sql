-- Every instant is an hour's start on the day built, so its priors are that day's.
SELECT as_of
FROM {{ ref('gold_flips_hourly') }}
WHERE dt = {{ run_day() }}
  AND (DATE(as_of) != dt OR as_of != TIMESTAMP_TRUNC(as_of, HOUR))
