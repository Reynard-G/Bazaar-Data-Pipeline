{#
    Margin episodes over every day of int_margin_runs (design doc 3.3.7, ADR-027). The logic
    is the margin_episodes macro, which gold_product_priors also reads as of a midnight.
#}
{{ margin_episodes() }}
