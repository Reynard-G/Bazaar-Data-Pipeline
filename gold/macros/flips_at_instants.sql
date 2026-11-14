{#
    The flips at a set of instants (design doc 3.3.9; spec 2026-10-14): flips_as_of's rules
    for every instant in `instants`, a query with one TIMESTAMP column, as_of, in one query.
    Everything read was known at its instant: the latest uncrossed book within
    max_bridge_seconds, the tax at that book, the episode holding the book (its start only), the
    priors for the instant's day, and the guard flags and weekly totals of the last complete hour.
    Returns every open flip with its guard flags, unranked and unfiltered.

    last_day, quotes_from_day and hours_from_day are DATE expressions over constants or the
    function's argument, never over `instants`, so BigQuery prunes each read to its partitions.
#}
{% macro flips_at_instants(instants, last_day, quotes_from_day, hours_from_day) -%}
WITH instants AS (
  {{ instants }}
),

latest AS (
  SELECT instants.as_of, quotes.*
  FROM {{ ref('stg_quotes') }} AS quotes
  JOIN instants
    ON quotes.source_timestamp <= instants.as_of
    AND TIMESTAMP_DIFF(instants.as_of, quotes.source_timestamp, MILLISECOND) <= {{ var('max_bridge_seconds') }} * 1000
  WHERE quotes.dt BETWEEN {{ quotes_from_day }} AND {{ last_day }}
    -- A crossed book is a glitch, skipped as the runs skip it.
    AND NOT quotes.is_crossed
  QUALIFY ROW_NUMBER() OVER (PARTITION BY instants.as_of, quotes.product_id ORDER BY quotes.source_timestamp DESC) = 1
),

books AS (
  SELECT
    latest.*,
    regime.bazaar_tax_rate,
    regime.tax_basis,
    latest.best_sell_price * (1 - regime.bazaar_tax_rate) - latest.best_buy_price AS net_margin_coins
  FROM latest
  JOIN {{ ref('dim_trading_regime') }} AS regime
    ON regime.valid_from <= latest.source_timestamp
    AND (regime.valid_to IS NULL OR latest.source_timestamp < regime.valid_to)
),

open_books AS (
  SELECT
    books.*,
    episodes.started_at,
    episodes.started_by,
    {{ margin_band('episodes.net_margin_pct_at_open') }} AS margin_band,
    TIMESTAMP_DIFF(books.as_of, episodes.started_at, MILLISECOND) / 1000 AS elapsed_seconds,
    -- How long the book itself shows the margin open. The time from the book to the instant
    -- is not known to be open, so the chance below reads this, not elapsed_seconds.
    TIMESTAMP_DIFF(books.source_timestamp, episodes.started_at, MILLISECOND) AS seen_open_ms
  FROM books
  -- The episode holding the book, which makes the book open. Only its start is read.
  JOIN {{ ref('fct_margin_episodes') }} AS episodes
    ON episodes.product_id = books.product_id
    AND episodes.started_at <= books.source_timestamp
    AND books.source_timestamp <= episodes.last_open_at
),

-- An hour's guard flags and weekly totals are read at its close, so each instant reads the
-- last hour that had closed by then.
last_hours AS (
  SELECT
    instants.as_of,
    hourly.product_id,
    hourly.is_guarded,
    hourly.is_above_popup_band,
    hourly.is_below_dump_band,
    hourly.is_thin,
    hourly.instant_buys_7d,
    hourly.instant_sells_7d
  FROM {{ ref('fct_product_hourly') }} AS hourly
  JOIN instants
    ON hourly.hour_start < TIMESTAMP_TRUNC(instants.as_of, HOUR)
  WHERE hourly.dt BETWEEN {{ hours_from_day }} AND {{ last_day }}
  QUALIFY ROW_NUMBER() OVER (PARTITION BY instants.as_of, hourly.product_id ORDER BY hourly.hour_start DESC) = 1
),

flips AS (
  SELECT
    open_books.*,
    last_hours.is_guarded,
    last_hours.is_above_popup_band,
    last_hours.is_below_dump_band,
    last_hours.is_thin,
    last_hours.instant_buys_7d,
    last_hours.instant_sells_7d,
    open_books.net_margin_coins * LEAST(
      LEAST(last_hours.instant_buys_7d, last_hours.instant_sells_7d) / 168,
      {{ trading_rule('max_units_per_order', 'DATE(open_books.as_of)') }}
    ) AS margin_coins_per_hour,
    -- survival_Ns is the share of margins lasting longer than N s, on a 20 s grid. Reaching
    -- 180 s is lasting longer than 160 s. A book that shows a margin open for k publications
    -- says only that it lasted at least that long, which is the survival one publication
    -- earlier, and nothing at all for an episode's first book. Rounded, since publications
    -- are not exactly 20 s apart. Dividing S(180) by S(elapsed) read 7.8 points high for
    -- first books from 2026-10-20 to 11-12; this reads 5.4 high.
    IF(
      open_books.seen_open_ms >= 180000,
      1.0,
      SAFE_DIVIDE(
        priors.survival_160s,
        CASE CAST(ROUND(open_books.seen_open_ms / 20000) AS INT64)
          WHEN 0 THEN 1.0
          {%- for step in survival_steps() if step < 180 %}
          WHEN {{ step // 20 + 1 }} THEN priors.survival_{{ step }}s
          {%- endfor %}
        END
      )
    ) AS chance_to_reach_180s,
    priors.instant_buys_per_hour,
    priors.instant_sells_per_hour
  FROM open_books
  JOIN last_hours
    ON last_hours.as_of = open_books.as_of
    AND last_hours.product_id = open_books.product_id
  LEFT JOIN {{ ref('product_priors') }} AS priors
    ON priors.product_id = open_books.product_id
    AND priors.margin_band = open_books.margin_band
    AND priors.dt = DATE(open_books.as_of)
)

SELECT
  flips.as_of,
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
  flips.instant_sells_per_hour,
  flips.is_guarded,
  flips.is_above_popup_band,
  flips.is_below_dump_band,
  flips.is_thin
FROM flips
LEFT JOIN {{ ref('dim_products') }} AS products
  ON products.product_id = flips.product_id
{%- endmacro %}
