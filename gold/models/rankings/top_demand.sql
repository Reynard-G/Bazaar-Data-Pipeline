SELECT *
FROM (
  SELECT
    ROW_NUMBER() OVER (ORDER BY candidates.instant_buys_7d DESC, candidates.product_id) AS rank,
    candidates.*
  FROM ({{ ranking_candidates() }}) AS candidates
  WHERE candidates.instant_buys_7d IS NOT NULL
)
WHERE rank <= {{ var('ranking_size') }}
