SELECT *
FROM (
  SELECT
    ROW_NUMBER() OVER (ORDER BY candidates.net_margin_coins DESC, candidates.product_id) AS rank,
    candidates.*
  FROM ({{ ranking_candidates() }}) AS candidates
  WHERE candidates.net_margin_coins > 0
)
WHERE rank <= {{ var('ranking_size') }}
