-- An interval belongs to the hour of its later snapshot, so an hour holds at most its own
-- 3,600 seconds and the one bridged interval reaching back into the hour before.
SELECT product_id, hour_start, buy_observed_seconds, sell_observed_seconds
FROM {{ ref('int_top_of_book_hourly') }}
WHERE dt = {{ run_day() }}
  AND GREATEST(buy_observed_seconds, sell_observed_seconds) > 3600 + {{ var('max_bridge_seconds') }}
