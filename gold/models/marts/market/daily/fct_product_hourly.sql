{#
    One row per product and hour of the day built (design doc 3.3.6). The close is the book at
    the hour's last snapshot, close_at: a side that is empty or crossed there has no close,
    even if it was priced earlier in the hour, so no margin rests on a price that is gone. The
    tax is read at close_at too, and Hypixel's weekly totals at the hour's last snapshot that is
    not a reset (int_weekly_total_resets), whose totals are blank. The 7-day average, and the
    earlier mids the changes compare against, come from the 1-hour candle closes. Only the
    sale is taxed (HYPIXEL_SOURCE section 5). Percentages are fractions, as in silver's
    spread_pct.

    Every hour holds about two roll-off windows, so its traded volume is only ever a lower
    bound. Per side, the table carries the volume of the hour's exact intervals, the seconds
    they cover, and a rate estimated from them. Demand for coins per hour comes from the
    weekly totals, which roll-off does not distort.
#}
{{ config(partitions=[run_day()]) }}

WITH candles AS (
  SELECT
    product_id,
    bucket_start AS hour_start,
    dt,
    best_buy_close,
    best_sell_close,
    best_sell_high,
    best_sell_low,
    (best_buy_close + best_sell_close) / 2 AS mid_price_close
  FROM {{ ref('fct_quote_candles_1h') }}
  -- The seven days before the day built feed avg_price_7d and the 24-hour and 7-day changes.
  WHERE dt BETWEEN DATE_SUB({{ run_day() }}, INTERVAL 7 DAY) AND {{ run_day() }}
),

averaged AS (
  SELECT
    *,
    AVG(mid_price_close) OVER previous_week AS mean_mid_7d,
    COUNT(mid_price_close) OVER previous_week AS mid_hours_7d
  FROM candles
  WINDOW previous_week AS (
    PARTITION BY product_id
    ORDER BY UNIX_SECONDS(hour_start)
    RANGE BETWEEN 604800 PRECEDING AND 1 PRECEDING
  )
),

last_snapshots AS (
  SELECT
    quote.product_id,
    TIMESTAMP_TRUNC(quote.source_timestamp, HOUR) AS hour_start,
    MAX(quote.source_timestamp) AS close_at,
    ARRAY_AGG(
      STRUCT(
        IF(quote.is_crossed, NULL, quote.best_buy_price) AS best_buy_price,
        IF(quote.is_crossed, NULL, quote.best_sell_price) AS best_sell_price
      )
      ORDER BY quote.source_timestamp DESC
      LIMIT 1
    )[OFFSET(0)] AS book,
    ARRAY_AGG(
      IF(
        reset.source_timestamp IS NULL,
        STRUCT(quote.quick_buy_moving_week, quote.quick_sell_moving_week),
        NULL
      )
      IGNORE NULLS
      ORDER BY quote.source_timestamp DESC
      LIMIT 1
    )[SAFE_OFFSET(0)] AS weekly_totals
  FROM {{ ref('stg_quotes') }} AS quote
  LEFT JOIN {{ ref('int_weekly_total_resets') }} AS reset
    ON reset.source_timestamp = quote.source_timestamp
    AND reset.dt = {{ run_day() }}
  WHERE quote.dt = {{ run_day() }}
  GROUP BY quote.product_id, hour_start
),

closes AS (
  SELECT
    product_id,
    hour_start,
    close_at,
    book.best_buy_price AS best_buy_close,
    book.best_sell_price AS best_sell_close,
    (book.best_buy_price + book.best_sell_price) / 2 AS mid_price_close,
    weekly_totals.quick_buy_moving_week AS instant_buys_7d,
    weekly_totals.quick_sell_moving_week AS instant_sells_7d
  FROM last_snapshots
),

volume AS (
  SELECT
    product_id,
    TIMESTAMP_TRUNC(source_timestamp, HOUR) AS hour_start,
    SUM(IF(instant_buys_basis = 'exact', instant_buys, NULL)) AS instant_buys_exact,
    SUM(IF(instant_buys_basis = 'exact', interval_ms, NULL)) / 1000 AS instant_buys_exact_seconds,
    SUM(IF(instant_sells_basis = 'exact', instant_sells, NULL)) AS instant_sells_exact,
    SUM(IF(instant_sells_basis = 'exact', interval_ms, NULL)) / 1000 AS instant_sells_exact_seconds
  FROM {{ ref('int_traded_volume') }}
  WHERE dt = {{ run_day() }}
  GROUP BY product_id, hour_start
),

measures AS (
  SELECT
    candle.product_id,
    candle.hour_start,
    closes.close_at,
    closes.best_buy_close,
    closes.best_sell_close,
    closes.mid_price_close,
    SAFE_DIVIDE(closes.mid_price_close, hour_ago.mid_price_close) - 1 AS mid_change_1h_pct,
    SAFE_DIVIDE(closes.mid_price_close, day_ago.mid_price_close) - 1 AS mid_change_24h_pct,
    SAFE_DIVIDE(closes.best_buy_close, day_ago.best_buy_close) - 1 AS buy_change_24h_pct,
    SAFE_DIVIDE(closes.best_sell_close, day_ago.best_sell_close) - 1 AS sell_change_24h_pct,
    SAFE_DIVIDE(closes.mid_price_close, week_ago.mid_price_close) - 1 AS mid_change_7d_pct,
    -- Of the best sell offer, the price an instant buyer pays.
    SAFE_DIVIDE(candle.best_sell_high - candle.best_sell_low, candle.best_sell_low) AS high_low_range_pct,
    IF(candle.mid_hours_7d >= {{ var('avg_price_min_hours') }}, candle.mean_mid_7d, NULL) AS avg_price_7d,
    -- BigQuery refuses an outer join on inequalities alone. Two matching intervals would
    -- fail the query, which the regime's tiling test rules out.
    (
      SELECT AS STRUCT regime.bazaar_tax_rate, regime.tax_basis
      FROM {{ ref('dim_trading_regime') }} AS regime
      WHERE regime.valid_from <= closes.close_at
        AND (regime.valid_to IS NULL OR closes.close_at < regime.valid_to)
    ) AS tax,
    closes.instant_buys_7d,
    closes.instant_sells_7d,
    volume.instant_buys_exact,
    volume.instant_buys_exact_seconds,
    volume.instant_sells_exact,
    volume.instant_sells_exact_seconds,
    competition.buy_outbids,
    competition.buy_retreats,
    competition.sell_undercuts,
    competition.sell_retreats,
    competition.buy_observed_seconds,
    competition.sell_observed_seconds,
    competition.buy_top_tenure_median_seconds,
    competition.sell_top_tenure_median_seconds
  FROM averaged AS candle
  LEFT JOIN candles AS hour_ago
    ON hour_ago.product_id = candle.product_id
    AND hour_ago.hour_start = TIMESTAMP_SUB(candle.hour_start, INTERVAL 1 HOUR)
  LEFT JOIN candles AS day_ago
    ON day_ago.product_id = candle.product_id
    AND day_ago.hour_start = TIMESTAMP_SUB(candle.hour_start, INTERVAL 24 HOUR)
  LEFT JOIN candles AS week_ago
    ON week_ago.product_id = candle.product_id
    AND week_ago.hour_start = TIMESTAMP_SUB(candle.hour_start, INTERVAL 168 HOUR)
  LEFT JOIN closes
    ON closes.product_id = candle.product_id
    AND closes.hour_start = candle.hour_start
  LEFT JOIN volume
    ON volume.product_id = candle.product_id
    AND volume.hour_start = candle.hour_start
  LEFT JOIN {{ ref('int_top_of_book_hourly') }} AS competition
    ON competition.product_id = candle.product_id
    AND competition.hour_start = candle.hour_start
    AND competition.dt = {{ run_day() }}
  WHERE candle.dt = {{ run_day() }}
),

margins AS (
  SELECT
    *,
    -- A whole-book move (Reynard, 2026-10-05): both sides moved the same way, scored by the
    -- side that moved less. The mid is not the score, since one side jumping alone or a
    -- spread blowing out moves it as much as a real move.
    IF(
      SIGN(buy_change_24h_pct) = SIGN(sell_change_24h_pct) AND SIGN(buy_change_24h_pct) != 0,
      SIGN(buy_change_24h_pct) * LEAST(ABS(buy_change_24h_pct), ABS(sell_change_24h_pct)),
      NULL
    ) AS book_change_24h_pct,
    best_sell_close * (1 - tax.bazaar_tax_rate) - best_buy_close AS net_margin_coins,
    SAFE_DIVIDE(best_sell_close, avg_price_7d) AS sell_vs_avg_7d,
    SAFE_DIVIDE(best_buy_close, avg_price_7d) AS buy_vs_avg_7d,
    LEAST(instant_buys_7d, instant_sells_7d) < {{ var('thin_demand_per_week') }} AS is_thin
  FROM measures
),

banded AS (
  SELECT
    *,
    sell_vs_avg_7d > {{ trading_rule('instant_buy_confirm_above_average', run_day()) }} AS is_above_popup_band,
    buy_vs_avg_7d < {{ trading_rule('instant_sell_confirm_below_average', run_day()) }} AS is_below_dump_band
  FROM margins
)

SELECT
  product_id,
  hour_start,
  close_at,
  best_buy_close,
  best_sell_close,
  mid_price_close,
  mid_change_1h_pct,
  mid_change_24h_pct,
  buy_change_24h_pct,
  sell_change_24h_pct,
  book_change_24h_pct,
  mid_change_7d_pct,
  high_low_range_pct,
  tax.bazaar_tax_rate,
  tax.tax_basis,
  net_margin_coins,
  SAFE_DIVIDE(net_margin_coins, best_buy_close) AS net_margin_pct,
  instant_buys_7d,
  instant_sells_7d,
  net_margin_coins * LEAST(
    LEAST(instant_buys_7d, instant_sells_7d) / 168,
    {{ trading_rule('max_units_per_order', run_day()) }}
  ) AS margin_coins_per_hour,
  instant_buys_exact,
  instant_buys_exact_seconds,
  IF(
    instant_buys_exact_seconds >= {{ var('volume_estimate_min_seconds') }},
    instant_buys_exact * 3600 / instant_buys_exact_seconds,
    NULL
  ) AS instant_buys_per_hour_estimate,
  instant_sells_exact,
  instant_sells_exact_seconds,
  IF(
    instant_sells_exact_seconds >= {{ var('volume_estimate_min_seconds') }},
    instant_sells_exact * 3600 / instant_sells_exact_seconds,
    NULL
  ) AS instant_sells_per_hour_estimate,
  avg_price_7d,
  sell_vs_avg_7d,
  buy_vs_avg_7d,
  is_above_popup_band,
  is_below_dump_band,
  is_thin,
  -- Unknown demand cannot be ranked by, so it counts as thin. An unknown average leaves the
  -- price bands unflagged, so on a product's first gold day only demand guards it.
  COALESCE(is_above_popup_band, FALSE)
    OR COALESCE(is_below_dump_band, FALSE)
    OR COALESCE(is_thin, TRUE) AS is_guarded,
  SAFE_DIVIDE(buy_outbids * 3600, buy_observed_seconds) AS buy_outbids_per_hour,
  SAFE_DIVIDE(buy_retreats * 3600, buy_observed_seconds) AS buy_retreats_per_hour,
  SAFE_DIVIDE(sell_undercuts * 3600, sell_observed_seconds) AS sell_undercuts_per_hour,
  SAFE_DIVIDE(sell_retreats * 3600, sell_observed_seconds) AS sell_retreats_per_hour,
  buy_top_tenure_median_seconds,
  sell_top_tenure_median_seconds,
  buy_observed_seconds,
  sell_observed_seconds,
  {{ run_day() }} AS dt
FROM banded
