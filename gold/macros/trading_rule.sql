{#
    The value of the trading_rules row in force on a date, as FLOAT64, or NULL when no row
    covers the date. `on_date` is a DATE expression from the calling query, qualified with
    that query's table alias: an unqualified valid_from would bind to the rule's own column.
#}
{% macro trading_rule(rule_name, on_date) -%}
  (
    SELECT CAST(rule.value AS FLOAT64)
    FROM {{ ref('trading_rules') }} AS rule
    WHERE rule.rule_name = '{{ rule_name }}'
      AND rule.valid_from <= {{ on_date }}
      AND (rule.valid_to IS NULL OR {{ on_date }} < rule.valid_to)
  )
{%- endmacro %}
