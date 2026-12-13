{#
    A BigQuery table function: it stores nothing and answers for whatever instant it is
    called with (ADR-028). dbt has no built-in materialization for one.
#}
{% materialization table_function, adapter='bigquery' -%}
  {%- set arguments = config.meta_get('arguments', as_of_time() ~ ' TIMESTAMP') -%}
  {{ run_hooks(pre_hooks) }}
  {% call statement('main') -%}
    CREATE OR REPLACE TABLE FUNCTION {{ this }}({{ arguments }}) AS (
      {{ sql }}
    )
  {%- endcall %}
  {{ run_hooks(post_hooks) }}
  {{ return({'relations': [this]}) }}
{%- endmaterialization %}
