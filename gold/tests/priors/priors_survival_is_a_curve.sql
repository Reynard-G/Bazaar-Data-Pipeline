-- Survival is a probability that never rises with duration (design doc 3.3.10).
{%- set steps = survival_steps() %}
SELECT product_id, margin_band
FROM {{ ref('gold_product_priors') }}
WHERE dt = {{ run_day() }}
  AND NOT (
    survival_0s <= 1
    AND survival_{{ steps[-1] }}s >= 0
    {%- for step in steps[1:] %}
    AND survival_{{ step }}s <= survival_{{ steps[loop.index0] }}s
    {%- endfor %}
  )
