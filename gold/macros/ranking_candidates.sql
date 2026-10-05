{#
    The rows every ranking chooses from (design doc 3.3.6): the last hour of the day built,
    guarded rows left out, named for dashboards. With keep_price_bands, only thin rows are
    left out: a price that doubled can be a real move, after a game update for example, so
    the movers keep such rows and show their band flags (Reynard, 2026-10-05). A backfill
    runs in date order, so the rankings it leaves describe the newest day.
#}
{% macro ranking_candidates(keep_price_bands=false) -%}
  SELECT
    hourly.product_id,
    products.display_name,
    hourly.hour_start,
    hourly.best_buy_close,
    hourly.best_sell_close,
    hourly.net_margin_coins,
    hourly.net_margin_pct,
    hourly.tax_basis,
    hourly.margin_coins_per_hour,
    hourly.instant_buys_7d,
    hourly.instant_sells_7d,
    hourly.mid_change_24h_pct,
    hourly.buy_outbids_per_hour,
    hourly.sell_undercuts_per_hour,
    hourly.is_above_popup_band,
    hourly.is_below_dump_band
  FROM {{ ref('gold_product_hourly') }} AS hourly
  LEFT JOIN {{ ref('gold_products') }} AS products
    ON products.product_id = hourly.product_id
  WHERE hourly.dt = {{ run_day() }}
    AND hourly.hour_start = (
      SELECT MAX(hour_start) FROM {{ ref('gold_product_hourly') }} WHERE dt = {{ run_day() }}
    )
    {% if keep_price_bands -%}
    AND NOT COALESCE(hourly.is_thin, TRUE)
    {%- else -%}
    AND NOT hourly.is_guarded
    {%- endif %}
{%- endmacro %}
