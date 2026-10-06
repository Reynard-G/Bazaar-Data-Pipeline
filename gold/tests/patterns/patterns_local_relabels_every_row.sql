-- Calls the deployed function, which the unit tests cannot: every cell comes back exactly once.
SELECT base_rows, relabelled_rows, relabelled_cells
FROM (
  SELECT
    (SELECT COUNT(*) FROM {{ ref('gold_product_patterns') }}) AS base_rows,
    COUNT(*) AS relabelled_rows,
    COUNT(DISTINCT CONCAT(product_id, '|', day_group, '|', CAST(hour_of_day AS STRING))) AS relabelled_cells
  FROM {{ ref('gold_product_patterns_local') }}('America/Chicago')
)
WHERE relabelled_rows != base_rows OR relabelled_cells != relabelled_rows
