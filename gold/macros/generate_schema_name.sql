{#
    Under the prod target a model goes to its configured dataset (staging, gold); under any
    other target everything goes to the target's own dataset, dbt_dev. dbt's default would
    prefix instead, giving dbt_dev_staging.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
  {{ generate_schema_name_for_env(custom_schema_name, node) }}
{%- endmacro %}
