{#
    Market-wide roll-off windows: the minutes in which old volume leaves Hypixel's weekly
    totals, so a rise between two snapshots understates the volume traded (design doc 3.3.5,
    ADR-023). Falls less than rolloff_quiet_seconds apart form a cluster, and a cluster with a
    snapshot in which at least rolloff_open_products products' weekly totals fall is a window.
    It starts at the cluster's first fall, since a batch can begin below the threshold, and ends
    rolloff_quiet_seconds after its last.

    A day reads only its own quotes. A cluster of falls that starts within rolloff_quiet_seconds
    of the day's first snapshot is the tail of the previous day's last batch, so it is a window
    whatever its size (is_carried_in).

    A reset's blank totals are not falls, so reset snapshots are left out and the snapshot after
    one is compared with the one before it (int_weekly_total_resets).
#}
{{ config(partitions=[run_day()]) }}

WITH week_changes AS (
  SELECT
    source_timestamp,
    quick_buy_moving_week - LAG(quick_buy_moving_week) OVER by_product AS buy_week_change,
    quick_sell_moving_week - LAG(quick_sell_moving_week) OVER by_product AS sell_week_change
  FROM {{ ref('stg_quotes') }}
  WHERE dt = {{ run_day() }}
    AND source_timestamp NOT IN (
      SELECT source_timestamp
      FROM {{ ref('int_weekly_total_resets') }}
      WHERE dt = {{ run_day() }}
    )
  WINDOW by_product AS (PARTITION BY product_id ORDER BY source_timestamp)
),

snapshots AS (
  SELECT
    source_timestamp,
    COUNTIF(buy_week_change < 0 OR sell_week_change < 0) AS falling_products
  FROM week_changes
  GROUP BY source_timestamp
),

falls AS (
  SELECT
    source_timestamp,
    falling_products,
    LAG(source_timestamp) OVER (ORDER BY source_timestamp) AS previous_fall_at
  FROM snapshots
  WHERE falling_products > 0
),

clusters AS (
  SELECT
    *,
    COUNTIF(
      previous_fall_at IS NULL
      OR TIMESTAMP_DIFF(source_timestamp, previous_fall_at, MILLISECOND) >= {{ var('rolloff_quiet_seconds') }} * 1000
    ) OVER (ORDER BY source_timestamp) AS cluster
  FROM falls
),

cluster_bounds AS (
  SELECT
    cluster,
    MIN(source_timestamp) AS first_fall_at,
    MAX(source_timestamp) AS last_fall_at,
    MAX(falling_products) AS peak_falling_products
  FROM clusters
  GROUP BY cluster
),

day_start AS (
  SELECT MIN(source_timestamp) AS first_snapshot_at
  FROM snapshots
)

SELECT
  bounds.first_fall_at AS window_start,
  TIMESTAMP_ADD(bounds.last_fall_at, INTERVAL {{ var('rolloff_quiet_seconds') }} SECOND) AS window_end,
  bounds.peak_falling_products,
  bounds.peak_falling_products < {{ var('rolloff_open_products') }} AS is_carried_in,
  {{ run_day() }} AS dt
FROM cluster_bounds AS bounds
CROSS JOIN day_start
WHERE bounds.peak_falling_products >= {{ var('rolloff_open_products') }}
  OR TIMESTAMP_DIFF(bounds.first_fall_at, day_start.first_snapshot_at, MILLISECOND)
    < {{ var('rolloff_quiet_seconds') }} * 1000
