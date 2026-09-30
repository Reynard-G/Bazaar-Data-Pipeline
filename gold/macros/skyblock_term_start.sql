{#
    The instant the mayor elected in SkyBlock year `election_year` takes office: Late Spring 27
    of the following year. SkyBlock time is fixed. Year 1 began at Unix time 1560275700, a year
    lasts 446,400 s, and a day 1,200 s. This is a prediction only; observed payloads decide the
    regime (ADR-026). `election_year` is any INT64 SQL expression.
#}
{% macro skyblock_term_start(election_year) -%}
  TIMESTAMP_SECONDS(1560275700 + 446400 * ({{ election_year }}) + 88 * 1200)
{%- endmacro %}
