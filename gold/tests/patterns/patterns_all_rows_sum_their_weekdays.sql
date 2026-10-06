-- Each date has one weekday, so an 'ALL' cell holds exactly the days and hours of its weekday
-- cells.
WITH every_day AS (
  SELECT product_id, hour_of_day, days_observed, hours_observed
  FROM {{ ref('gold_product_patterns') }}
  WHERE day_group = 'ALL'
),

weekdays AS (
  SELECT product_id, hour_of_day, SUM(days_observed) AS days_observed, SUM(hours_observed) AS hours_observed
  FROM {{ ref('gold_product_patterns') }}
  WHERE day_group != 'ALL'
  GROUP BY product_id, hour_of_day
)

SELECT
  COALESCE(every_day.product_id, weekdays.product_id) AS product_id,
  COALESCE(every_day.hour_of_day, weekdays.hour_of_day) AS hour_of_day
FROM every_day
FULL OUTER JOIN weekdays
  ON weekdays.product_id = every_day.product_id
  AND weekdays.hour_of_day = every_day.hour_of_day
WHERE every_day.days_observed IS DISTINCT FROM weekdays.days_observed
  OR every_day.hours_observed IS DISTINCT FROM weekdays.hours_observed
