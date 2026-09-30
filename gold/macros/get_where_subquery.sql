{#
    Replaces dbt's own macro so a test's `where` config can say `dt = __day__`. YAML configs
    are rendered without project macros, so the placeholder is swapped for run_day() here, at
    execution, where a missing day fails with run_day's message. This is the workaround dbt's
    documentation gives for the `where` config.
#}
{% macro get_where_subquery(relation) -%}
  {%- set where = config.get('where') -%}
  {%- if where -%}
    {%- set where = where | replace('__day__', run_day()) -%}
    (SELECT * FROM {{ relation }} WHERE {{ where }}) AS dbt_subquery
  {%- else -%}
    {{ relation }}
  {%- endif -%}
{%- endmacro %}
