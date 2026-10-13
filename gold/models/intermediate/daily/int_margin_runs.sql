{#
    Every run of one margin state, open or closed, per product within the day built (design
    doc 3.3.7, ADR-027). The margin is open while net_margin_pct, after the tax in force at
    the snapshot, exceeds episode_min_margin_pct; an empty side leaves it NULL, which counts
    as closed. A crossed snapshot is skipped, so the gap rule bridges it. A run breaks on a
    change of state, on a gap of more than max_bridge_seconds to the product's previous usable
    snapshot, and at midnight, so a day rebuilds from its own silver alone.
    gold_margin_episodes joins open runs across midnight, and reads the closed runs to tell a
    margin that closed from a gap.

    Volume comes from the exact intervals of int_traded_volume ending inside the run: the
    interval ending at its first snapshot is the one in which the state changed. A run longer
    than about 15 minutes nearly always crosses a roll-off window, so volume is kept with the
    seconds it covers rather than summed with a basis.
#}
{{ config(partitions=[run_day()], cluster_by=['product_id']) }}

WITH snapshot_taxes AS (
  SELECT
    snapshot.source_timestamp,
    regime.bazaar_tax_rate,
    regime.tax_basis
  FROM (
    SELECT DISTINCT source_timestamp
    FROM {{ ref('stg_quotes') }}
    WHERE dt = {{ run_day() }}
  ) AS snapshot
  -- An inner join, so a snapshot outside every regime interval drops out and
  -- margin_runs_cover_every_usable_quote fails, rather than its margins reading closed.
  JOIN {{ ref('int_trading_regime') }} AS regime
    ON regime.valid_from <= snapshot.source_timestamp
    AND (regime.valid_to IS NULL OR snapshot.source_timestamp < regime.valid_to)
),

states AS (
  SELECT
    quote.product_id,
    quote.source_timestamp,
    quote.best_buy_price,
    quote.best_sell_price,
    quote.best_buy_amount,
    quote.best_sell_amount,
    taxes.tax_basis,
    SAFE_DIVIDE(
      quote.best_sell_price * (1 - taxes.bazaar_tax_rate) - quote.best_buy_price,
      quote.best_buy_price
    ) AS net_margin_pct
  FROM {{ ref('stg_quotes') }} AS quote
  JOIN snapshot_taxes AS taxes
    ON taxes.source_timestamp = quote.source_timestamp
  WHERE quote.dt = {{ run_day() }}
    AND NOT quote.is_crossed
),

breaks AS (
  SELECT
    *,
    LAG(source_timestamp) OVER by_time AS previous_at,
    LAG(is_open) OVER by_time AS previous_is_open
  FROM (
    SELECT *, COALESCE(net_margin_pct > {{ var('episode_min_margin_pct') }}, FALSE) AS is_open
    FROM states
  )
  WINDOW by_time AS (PARTITION BY product_id ORDER BY source_timestamp)
),

numbered AS (
  SELECT
    *,
    COUNTIF(
      previous_at IS NULL
      OR is_open != previous_is_open
      OR TIMESTAMP_DIFF(source_timestamp, previous_at, MILLISECOND) > {{ var('max_bridge_seconds') }} * 1000
    ) OVER (PARTITION BY product_id ORDER BY source_timestamp) AS run_number
  FROM breaks
),

runs AS (
  SELECT
    product_id,
    run_number,
    MIN(source_timestamp) AS run_start_at,
    MAX(source_timestamp) AS run_end_at,
    ANY_VALUE(is_open) AS is_open,
    COUNT(*) AS snapshots,
    AVG(net_margin_pct) AS mean_net_margin_pct,
    MAX(net_margin_pct) AS max_net_margin_pct,
    MIN(net_margin_pct) AS min_net_margin_pct,
    ARRAY_AGG(
      STRUCT(net_margin_pct, best_buy_price, best_sell_price)
      ORDER BY source_timestamp
      LIMIT 1
    )[OFFSET(0)] AS at_open,
    MIN(best_buy_amount) AS min_best_buy_amount,
    MIN(best_sell_amount) AS min_best_sell_amount,
    IF(LOGICAL_AND(tax_basis = 'reviewed'), 'reviewed', 'assumed_base') AS tax_basis
  FROM numbered
  GROUP BY product_id, run_number
),

volume AS (
  SELECT
    runs.product_id,
    runs.run_number,
    SUM(IF(traded.instant_buys_basis = 'exact', traded.instant_buys, NULL)) AS instant_buys_exact,
    SUM(IF(traded.instant_buys_basis = 'exact', traded.interval_ms, NULL)) / 1000 AS instant_buys_exact_seconds,
    SUM(IF(traded.instant_sells_basis = 'exact', traded.instant_sells, NULL)) AS instant_sells_exact,
    SUM(IF(traded.instant_sells_basis = 'exact', traded.interval_ms, NULL)) / 1000 AS instant_sells_exact_seconds
  FROM runs
  JOIN {{ ref('int_traded_volume') }} AS traded
    ON traded.product_id = runs.product_id
    AND traded.source_timestamp > runs.run_start_at
    AND traded.source_timestamp <= runs.run_end_at
  WHERE traded.dt = {{ run_day() }}
  GROUP BY runs.product_id, runs.run_number
)

SELECT
  runs.product_id,
  runs.run_start_at,
  runs.run_end_at,
  runs.is_open,
  runs.snapshots,
  runs.mean_net_margin_pct,
  runs.max_net_margin_pct,
  runs.min_net_margin_pct,
  runs.at_open.net_margin_pct AS net_margin_pct_at_open,
  runs.at_open.best_buy_price AS best_buy_price_at_open,
  runs.at_open.best_sell_price AS best_sell_price_at_open,
  runs.min_best_buy_amount,
  runs.min_best_sell_amount,
  volume.instant_buys_exact,
  volume.instant_buys_exact_seconds,
  volume.instant_sells_exact,
  volume.instant_sells_exact_seconds,
  runs.tax_basis,
  {{ run_day() }} AS dt
FROM runs
LEFT JOIN volume
  ON volume.product_id = runs.product_id
  AND volume.run_number = runs.run_number
