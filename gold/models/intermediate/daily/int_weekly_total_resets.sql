{#
    Snapshots in which Hypixel served its weekly totals blank: its first publication after a
    restart, which shows every total as 0 or leaves quick_status empty, and can list fewer
    products. The next publication restores the totals, so comparing with a reset would count a
    whole week as traded in one interval. A snapshot is a reset when at least
    weekly_total_reset_share of its products show no positive total on either side.
#}
{{ config(partitions=[run_day()]) }}

SELECT
  source_timestamp,
  COUNT(*) AS products,
  COUNTIF(COALESCE(quick_buy_moving_week, 0) <= 0 AND COALESCE(quick_sell_moving_week, 0) <= 0) AS products_without_total,
  {{ run_day() }} AS dt
FROM {{ ref('stg_quotes') }}
WHERE dt = {{ run_day() }}
GROUP BY source_timestamp
HAVING products_without_total >= {{ var('weekly_total_reset_share') }} * products
