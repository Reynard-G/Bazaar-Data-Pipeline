SELECT window_start, window_end, next_window_start
FROM (
  SELECT
    window_start,
    window_end,
    LEAD(window_start) OVER (ORDER BY window_start) AS next_window_start
  FROM {{ ref('int_rolloff_windows') }}
  WHERE dt = {{ run_day() }}
)
WHERE window_start >= window_end
  OR next_window_start < window_end
