{#
    The basis of a sum of interval volumes, as an aggregate expression. Volume is never
    negative, so an unknown interval can only add to the sum of the known ones, which is
    therefore a lower bound. A row whose basis is missing counts as not exact.
#}
{% macro combined_volume_basis(volume, basis) -%}
  CASE
    WHEN COUNT({{ volume }}) = 0 THEN 'unknown'
    WHEN LOGICAL_AND(COALESCE({{ basis }} = 'exact', FALSE)) THEN 'exact'
    ELSE 'lower_bound'
  END
{%- endmacro %}
