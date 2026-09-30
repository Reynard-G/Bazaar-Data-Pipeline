{#
    The UTC day a run builds or tests, as a DATE literal. Every day-partitioned model and
    every day-filtered test reads it. It has no default, because a forgotten --vars would
    otherwise build or test some other day without saying so.
#}
{% macro run_day() -%}
  {%- if var('day') is none and execute -%}
    {{ exceptions.raise_compiler_error("No day to build: pass --vars '{day: YYYY-MM-DD}'") }}
  {%- endif -%}
  DATE '{{ var("day") }}'
{%- endmacro %}
