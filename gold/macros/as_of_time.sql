{#
    The instant a table function answers for. In the function's body it renders the
    function's own argument; a unit test overrides this macro with a timestamp literal, so the
    same SQL runs as an ordinary query. Named as_of_time rather than t so it cannot be
    mistaken for a column.
#}
{% macro as_of_time() -%}
  as_of_time
{%- endmacro %}
