SELECT *
FROM (
  SELECT
    ROW_NUMBER() OVER (ORDER BY ABS(candidates.mid_change_24h_pct) DESC, candidates.product_id) AS rank,
    candidates.*
  FROM ({{ ranking_candidates(keep_price_bands=true) }}) AS candidates
  WHERE candidates.mid_change_24h_pct IS NOT NULL
)
WHERE rank <= {{ var('ranking_size') }}
