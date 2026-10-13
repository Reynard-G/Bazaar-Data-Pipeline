{#
    The durations, in seconds, at which the priors keep survival: every 20 s, one publication,
    up to the flip mart's 180 s, then 300 and 600 (design doc 3.3.8).
#}
{% macro survival_steps() -%}
  {{ return([0, 20, 40, 60, 80, 100, 120, 140, 160, 180, 300, 600]) }}
{%- endmacro %}
