{#
    Products whose whole book moved over 24 hours: the buy order and the sell offer both rose or
    both fell since the same hour a day earlier, scored by the side that moved less (Reynard,
    2026-10-05). The mid is not the score, since one side jumping alone, a drained side or a
    blown-out spread, moves it as much as a real move. As for mid_change_24h_pct, the earlier
    closes are the 1-hour candle's.
#}
WITH day_ago AS (
  SELECT product_id, bucket_start, best_buy_close, best_sell_close
  FROM {{ ref('gold_quote_candles_1h') }}
  WHERE dt = DATE_SUB({{ run_day() }}, INTERVAL 1 DAY)
),

changes AS (
  SELECT
    candidates.*,
    SAFE_DIVIDE(candidates.best_buy_close, day_ago.best_buy_close) - 1 AS buy_change_24h_pct,
    SAFE_DIVIDE(candidates.best_sell_close, day_ago.best_sell_close) - 1 AS sell_change_24h_pct
  FROM ({{ ranking_candidates(keep_price_bands=true) }}) AS candidates
  LEFT JOIN day_ago
    ON day_ago.product_id = candidates.product_id
    AND day_ago.bucket_start = TIMESTAMP_SUB(candidates.hour_start, INTERVAL 24 HOUR)
),

book_changes AS (
  SELECT
    *,
    IF(
      SIGN(buy_change_24h_pct) = SIGN(sell_change_24h_pct) AND SIGN(buy_change_24h_pct) != 0,
      SIGN(buy_change_24h_pct) * LEAST(ABS(buy_change_24h_pct), ABS(sell_change_24h_pct)),
      NULL
    ) AS book_change_24h_pct
  FROM changes
)

SELECT *
FROM (
  SELECT
    ROW_NUMBER() OVER (ORDER BY ABS(book_change_24h_pct) DESC, product_id) AS rank,
    *
  FROM book_changes
  WHERE book_change_24h_pct IS NOT NULL
)
WHERE rank <= {{ var('ranking_size') }}
