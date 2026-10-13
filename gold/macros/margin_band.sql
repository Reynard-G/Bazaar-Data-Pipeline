{#
    The band of margin at open the priors are kept by (design doc 3.3.8). The flip mart
    looks a flip's band up with the same macro, so the two always agree.
#}
{% macro margin_band(margin_pct) -%}
  CASE
    WHEN {{ margin_pct }} < 0.01 THEN '0-1%'
    WHEN {{ margin_pct }} < 0.03 THEN '1-3%'
    WHEN {{ margin_pct }} < 0.10 THEN '3-10%'
    ELSE '10%+'
  END
{%- endmacro %}
