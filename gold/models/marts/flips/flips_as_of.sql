{#
    The best flips as of any instant (design doc 3.3.9, ADR-028): a table function, called as
    flips_as_of(TIMESTAMP '...'). The rules are the flips_at_instants macro, for this one instant;
    flips_hourly evaluates the same macro at every hour's start.

    Ranked by coins per hour (Reynard, 2026-10-12): the margin in coins at the
    book times the slower side's hourly demand, capped at one order, guarded and thin
    products left out. The chance of reaching 180 s is S(160), the share of margins lasting
    longer than 160 s, over the survival one publication before the time the latest book
    shows the margin open (flips_at_instants).
#}
{{ config(materialized='table_function') }}

SELECT
  ROW_NUMBER() OVER (ORDER BY margin_coins_per_hour DESC, product_id) AS rank,
  * EXCEPT (as_of, is_guarded, is_above_popup_band, is_below_dump_band, is_thin)
FROM ({{ flips_at_instants(
  instants='SELECT ' ~ as_of_time() ~ ' AS as_of',
  last_day='DATE(' ~ as_of_time() ~ ')',
  quotes_from_day='DATE(TIMESTAMP_SUB(' ~ as_of_time() ~ ', INTERVAL ' ~ var('max_bridge_seconds') ~ ' SECOND))',
  hours_from_day='DATE_SUB(DATE(' ~ as_of_time() ~ '), INTERVAL 1 DAY)'
) }})
WHERE NOT is_guarded
  AND margin_coins_per_hour > 0
