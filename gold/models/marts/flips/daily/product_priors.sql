{#
    Point-in-time priors (design doc 3.3.8, ADR-028): per product and band of margin at open,
    how long the margins seen opening in the priors_window_days before the day lasted, as
    known at the day's midnight. The episodes are rebuilt from the runs before that midnight,
    so one still open then is censored at its last open snapshot, and only the volume traded
    before midnight counts. Only episodes seen opening are learned from (Reynard,
    2026-10-12): the start of one caught after a collection gap is unknown, and those lean
    long.

    Survival is Kaplan-Meier, so a censored episode counts as having lasted at least its
    duration rather than being dropped, which would bias durations short. It is kept every
    20 s up to 180 s, which the flip mart's chance of reaching 180 s needs at any elapsed
    time, and at 300 and 600 s.
#}
{{ config(partitions=[run_day()]) }}

WITH episodes AS (
  SELECT *
  -- One day more than the window, so an episode opening at the window's first midnight
  -- still sees the run before it, which decides started_by.
  FROM ({{ margin_episodes(
    from_day='DATE_SUB(' ~ run_day() ~ ', INTERVAL ' ~ (var('priors_window_days') + 1) ~ ' DAY)',
    before_day=run_day()
  ) }})
  WHERE started_by = 'margin_opened'
    AND started_at >= TIMESTAMP(DATE_SUB({{ run_day() }}, INTERVAL {{ var('priors_window_days') }} DAY))
),

observations AS (
  SELECT
    product_id,
    {{ margin_band('net_margin_pct_at_open') }} AS margin_band,
    duration_seconds,
    NOT is_censored AS is_closed,
    instant_buys_exact,
    instant_buys_exact_seconds,
    instant_sells_exact,
    instant_sells_exact_seconds
  FROM episodes
),

closings AS (
  -- Kaplan-Meier's factor at each duration some episode closed at: 1 - closed / at risk,
  -- where every episode lasting at least that long, censored or not, is at risk.
  SELECT product_id, margin_band, duration_seconds, 1 - closed / at_risk AS factor
  FROM (
    SELECT
      *,
      SUM(ended) OVER (PARTITION BY product_id, margin_band ORDER BY duration_seconds DESC) AS at_risk
    FROM (
      SELECT product_id, margin_band, duration_seconds, COUNTIF(is_closed) AS closed, COUNT(*) AS ended
      FROM observations
      GROUP BY product_id, margin_band, duration_seconds
    )
  )
  WHERE closed > 0
),

survival_by_step AS (
  SELECT
    bands.product_id,
    bands.margin_band,
    step,
    -- Zero has no logarithm, so a zero factor zeroes the product, as in dim_trading_regime.
    -- Rounded, so a rebuild reproduces it whatever order the logarithms are summed in.
    ROUND(IF(
      LOGICAL_OR(closings.factor = 0), 0,
      EXP(COALESCE(SUM(LN(NULLIF(closings.factor, 0))), 0))
    ), 6) AS survival
  FROM (SELECT DISTINCT product_id, margin_band FROM observations) AS bands
  CROSS JOIN UNNEST({{ survival_steps() }}) AS step
  LEFT JOIN closings
    ON closings.product_id = bands.product_id
    AND closings.margin_band = bands.margin_band
    -- Durations are whole publications, which are not exactly 20 s apart: a closing counts
    -- at its nearest step, so one after 20.2 s has closed by 20 s.
    AND closings.duration_seconds <= step + 10
  GROUP BY bands.product_id, bands.margin_band, step
),

curves AS (
  SELECT
    product_id,
    margin_band,
    {%- for step in survival_steps() %}
    MAX(IF(step = {{ step }}, survival, NULL)) AS survival_{{ step }}s{{ "," if not loop.last }}
    {%- endfor %}
  FROM survival_by_step
  GROUP BY product_id, margin_band
),

medians AS (
  SELECT product_id, margin_band, MIN(IF(survival <= 0.5, duration_seconds, NULL)) AS median_duration_seconds
  FROM (
    SELECT
      product_id,
      margin_band,
      duration_seconds,
      ROUND(IF(
        LOGICAL_OR(factor = 0) OVER by_time, 0,
        EXP(SUM(LN(NULLIF(factor, 0))) OVER by_time)
      ), 6) AS survival
    FROM closings
    WINDOW by_time AS (PARTITION BY product_id, margin_band ORDER BY duration_seconds)
  )
  GROUP BY product_id, margin_band
),

summary AS (
  SELECT
    product_id,
    margin_band,
    COUNT(*) AS episodes,
    COUNTIF(is_closed) AS episodes_closed,
    SUM(instant_buys_exact) AS instant_buys_exact,
    -- Whole milliseconds, as in margin_episodes.
    SUM(CAST(ROUND(instant_buys_exact_seconds * 1000) AS INT64)) / 1000 AS instant_buys_exact_seconds,
    SUM(instant_sells_exact) AS instant_sells_exact,
    SUM(CAST(ROUND(instant_sells_exact_seconds * 1000) AS INT64)) / 1000 AS instant_sells_exact_seconds
  FROM observations
  GROUP BY product_id, margin_band
)

SELECT
  summary.product_id,
  summary.margin_band,
  summary.episodes,
  summary.episodes_closed,
  {%- for step in survival_steps() %}
  curves.survival_{{ step }}s,
  {%- endfor %}
  medians.median_duration_seconds,
  IF(
    summary.instant_buys_exact_seconds >= {{ var('volume_estimate_min_seconds') }},
    summary.instant_buys_exact * 3600 / summary.instant_buys_exact_seconds,
    NULL
  ) AS instant_buys_per_hour,
  IF(
    summary.instant_sells_exact_seconds >= {{ var('volume_estimate_min_seconds') }},
    summary.instant_sells_exact * 3600 / summary.instant_sells_exact_seconds,
    NULL
  ) AS instant_sells_per_hour,
  {{ run_day() }} AS dt
FROM summary
JOIN curves
  ON curves.product_id = summary.product_id
  AND curves.margin_band = summary.margin_band
LEFT JOIN medians
  ON medians.product_id = summary.product_id
  AND medians.margin_band = summary.margin_band
