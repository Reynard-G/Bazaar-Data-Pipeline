SELECT *
FROM (
  SELECT
    ROW_NUMBER() OVER (ORDER BY candidates.margin_coins_per_hour DESC, candidates.product_id) AS rank,
    candidates.*
  FROM ({{ ranking_candidates() }}) AS candidates
  WHERE candidates.margin_coins_per_hour > 0
)
WHERE rank <= {{ var('ranking_size') }}
