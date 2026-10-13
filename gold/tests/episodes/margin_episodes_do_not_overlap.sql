-- Each episode is ordered in itself and ends before the product's next one starts.
SELECT episode_id
FROM (
  SELECT
    *,
    LEAD(started_at) OVER (PARTITION BY product_id ORDER BY started_at) AS next_started_at
  FROM {{ ref('gold_margin_episodes') }}
)
WHERE last_open_at < started_at
  OR closed_at <= last_open_at
  OR next_started_at <= COALESCE(closed_at, last_open_at)
