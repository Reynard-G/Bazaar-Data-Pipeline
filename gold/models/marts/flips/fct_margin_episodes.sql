{#
    Margin episodes over every day of fct_margin_runs (design doc 3.3.7, ADR-027). The logic
    is the margin_episodes macro, which product_priors also reads as of a midnight.
#}
{{ config(materialized='view') }}

{{ margin_episodes() }}
