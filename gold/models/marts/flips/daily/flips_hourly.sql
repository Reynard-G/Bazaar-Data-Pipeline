{#
    The flips at every hour's start of the day built (spec 2026-10-14): the flips_at_instants
    macro at 00:00 to 23:00 UTC, guarded rows kept with their flags, for dashboard A. The 00:00
    instant reads the previous day's last book and 23:00 hour, which is why both reads start a
    day early. Every instant falls on the day built, so its priors are that day's.
#}
{{ config(partitions=[run_day()]) }}

WITH flips AS (
  SELECT *
  FROM ({{ flips_at_instants(
    instants='SELECT as_of FROM UNNEST(GENERATE_TIMESTAMP_ARRAY(TIMESTAMP(' ~ run_day() ~ '), TIMESTAMP_ADD(TIMESTAMP(' ~ run_day() ~ '), INTERVAL 23 HOUR), INTERVAL 1 HOUR)) AS as_of',
    last_day=run_day(),
    quotes_from_day='DATE_SUB(' ~ run_day() ~ ', INTERVAL 1 DAY)',
    hours_from_day='DATE_SUB(' ~ run_day() ~ ', INTERVAL 1 DAY)'
  ) }})
)

SELECT
  as_of,
  IF(
    NOT is_guarded AND margin_coins_per_hour > 0,
    ROW_NUMBER() OVER (
      PARTITION BY as_of, COALESCE(NOT is_guarded AND margin_coins_per_hour > 0, FALSE)
      ORDER BY margin_coins_per_hour DESC, product_id
    ),
    NULL
  ) AS rank,
  * EXCEPT (as_of),
  {{ run_day() }} AS dt
FROM flips
