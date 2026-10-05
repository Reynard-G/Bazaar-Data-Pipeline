{#
    Rolls the day's candles up to a coarser bucket, HOUR or DAY (design doc 3.3.5): the first
    non-null open, the last non-null close, the extremes, summed counts and volumes, and the
    combined volume basis. Every part combines associatively, so a day rolls up from hours
    exactly as from minutes, reading a sixtieth of the rows. The source bucket's start is
    renamed so that ordering by it cannot be confused with the output bucket_start.
#}
{% macro candle_rollup(granularity, source_model) -%}
WITH sources AS (
  SELECT
    * EXCEPT (bucket_start),
    bucket_start AS source_start,
    TIMESTAMP_TRUNC(bucket_start, {{ granularity }}) AS rollup_start
  FROM {{ ref(source_model) }}
  WHERE dt = {{ run_day() }}
)

SELECT
  product_id,
  rollup_start AS bucket_start,
  ARRAY_AGG(best_buy_open IGNORE NULLS ORDER BY source_start LIMIT 1)[SAFE_OFFSET(0)] AS best_buy_open,
  MAX(best_buy_high) AS best_buy_high,
  MIN(best_buy_low) AS best_buy_low,
  ARRAY_AGG(best_buy_close IGNORE NULLS ORDER BY source_start DESC LIMIT 1)[SAFE_OFFSET(0)] AS best_buy_close,
  ARRAY_AGG(best_sell_open IGNORE NULLS ORDER BY source_start LIMIT 1)[SAFE_OFFSET(0)] AS best_sell_open,
  MAX(best_sell_high) AS best_sell_high,
  MIN(best_sell_low) AS best_sell_low,
  ARRAY_AGG(best_sell_close IGNORE NULLS ORDER BY source_start DESC LIMIT 1)[SAFE_OFFSET(0)] AS best_sell_close,
  SUM(crossed_count) AS crossed_count,
  SUM(instant_buy_volume) AS instant_buy_volume,
  {{ combined_volume_basis('instant_buy_volume', 'instant_buy_volume_basis') }} AS instant_buy_volume_basis,
  SUM(instant_sell_volume) AS instant_sell_volume,
  {{ combined_volume_basis('instant_sell_volume', 'instant_sell_volume_basis') }} AS instant_sell_volume_basis,
  SUM(sample_count) AS sample_count,
  SUM(market_snapshot_count) AS market_snapshot_count,
  {{ run_day() }} AS dt
FROM sources
GROUP BY product_id, rollup_start
{%- endmacro %}
