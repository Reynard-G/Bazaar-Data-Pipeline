{#
    The time zone gold_product_patterns_local relabels to. In the function's body it renders the
    function's own argument, declared in the model's config; a unit test overrides this macro
    with a string literal, as as_of_time() is overridden.
#}
{% macro pattern_time_zone() -%}
  time_zone
{%- endmacro %}
