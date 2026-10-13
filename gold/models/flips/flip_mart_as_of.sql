{#
    The best flips as of any instant (design doc 3.3.9, ADR-028): a table function, called as
    flip_mart_as_of(TIMESTAMP '...'). Everything it reads was known at that instant: each
    product's latest usable book at or before it, none if older than max_bridge_seconds; the
    tax in force at that book; the episode holding the book, for its start only, never its
    end; the priors for the day; and the guard flags and weekly totals of the last complete
    hour, since an hour's own are read at its close.

    Ranked by the rankings' coins per hour (Reynard, 2026-10-12): the margin in coins at the
    book times the slower side's hourly demand, capped at one order, guarded and thin
    products left out. The chance of reaching 180 s is S(180) / S(elapsed) from the priors,
    elapsed rounded down to the 20 s step they keep, so it can only understate.
#}
{{ config(materialized='table_function') }}

WITH latest AS (
  SELECT *
  FROM {{ ref('stg_quotes') }}
  -- The day max_bridge_seconds before t as well, so a book from just before midnight counts.
  WHERE dt BETWEEN DATE(TIMESTAMP_SUB({{ as_of_time() }}, INTERVAL {{ var('max_bridge_seconds') }} SECOND))
      AND DATE({{ as_of_time() }})
    AND source_timestamp <= {{ as_of_time() }}
    -- A crossed book is a glitch, skipped as the runs skip it.
    AND NOT is_crossed
  QUALIFY ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY source_timestamp DESC) = 1
),

books AS (
  SELECT
    latest.*,
    regime.bazaar_tax_rate,
    regime.tax_basis,
    latest.best_sell_price * (1 - regime.bazaar_tax_rate) - latest.best_buy_price AS net_margin_coins
  FROM latest
  JOIN {{ ref('int_trading_regime') }} AS regime
    ON regime.valid_from <= latest.source_timestamp
    AND (regime.valid_to IS NULL OR latest.source_timestamp < regime.valid_to)
  WHERE TIMESTAMP_DIFF({{ as_of_time() }}, latest.source_timestamp, MILLISECOND) <= {{ var('max_bridge_seconds') }} * 1000
),

open_books AS (
  SELECT
    books.*,
    episodes.started_at,
    episodes.started_by,
    {{ margin_band('episodes.net_margin_pct_at_open') }} AS margin_band,
    TIMESTAMP_DIFF({{ as_of_time() }}, episodes.started_at, MILLISECOND) / 1000 AS elapsed_seconds
  FROM books
  -- The episode holding the book, which makes the book open. Only its start is read.
  JOIN {{ ref('gold_margin_episodes') }} AS episodes
    ON episodes.product_id = books.product_id
    AND episodes.started_at <= books.source_timestamp
    AND books.source_timestamp <= episodes.last_open_at
),

last_hours AS (
  SELECT product_id, is_guarded, instant_buys_7d, instant_sells_7d
  FROM {{ ref('gold_product_hourly') }}
  WHERE dt BETWEEN DATE_SUB(DATE({{ as_of_time() }}), INTERVAL 1 DAY) AND DATE({{ as_of_time() }})
    AND hour_start < TIMESTAMP_TRUNC({{ as_of_time() }}, HOUR)
  QUALIFY ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY hour_start DESC) = 1
),

flips AS (
  SELECT
    open_books.*,
    last_hours.is_guarded,
    last_hours.instant_buys_7d,
    last_hours.instant_sells_7d,
    open_books.net_margin_coins * LEAST(
      LEAST(last_hours.instant_buys_7d, last_hours.instant_sells_7d) / 168,
      {{ trading_rule('max_units_per_order', 'DATE(' ~ as_of_time() ~ ')') }}
    ) AS margin_coins_per_hour,
    IF(
      open_books.elapsed_seconds >= 180,
      1.0,
      SAFE_DIVIDE(
        priors.survival_180s,
        CASE CAST(FLOOR(open_books.elapsed_seconds / 20) AS INT64)
          {%- for step in survival_steps() if step < 180 %}
          WHEN {{ step // 20 }} THEN priors.survival_{{ step }}s
          {%- endfor %}
        END
      )
    ) AS chance_to_reach_180s,
    priors.instant_buys_per_hour,
    priors.instant_sells_per_hour
  FROM open_books
  JOIN last_hours
    ON last_hours.product_id = open_books.product_id
  LEFT JOIN {{ ref('gold_product_priors') }} AS priors
    ON priors.product_id = open_books.product_id
    AND priors.margin_band = open_books.margin_band
    AND priors.dt = DATE({{ as_of_time() }})
)

SELECT
  ROW_NUMBER() OVER (ORDER BY flips.margin_coins_per_hour DESC, flips.product_id) AS rank,
  flips.product_id,
  products.display_name,
  flips.source_timestamp AS quoted_at,
  flips.best_buy_price,
  flips.best_sell_price,
  flips.best_buy_amount,
  flips.best_sell_amount,
  flips.bazaar_tax_rate,
  flips.tax_basis,
  flips.net_margin_coins,
  SAFE_DIVIDE(flips.net_margin_coins, flips.best_buy_price) AS net_margin_pct,
  flips.margin_coins_per_hour,
  flips.instant_buys_7d,
  flips.instant_sells_7d,
  flips.started_at,
  flips.elapsed_seconds,
  flips.started_by != 'margin_opened' AS elapsed_is_minimum,
  flips.margin_band,
  flips.chance_to_reach_180s,
  flips.instant_buys_per_hour,
  flips.instant_sells_per_hour
FROM flips
LEFT JOIN {{ ref('gold_products') }} AS products
  ON products.product_id = flips.product_id
WHERE NOT flips.is_guarded
  AND flips.margin_coins_per_hour > 0
