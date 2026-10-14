{{ config(partitions=[run_day()]) }}

{{ candle_rollup('DAY', 'fct_quote_candles_1h') }}
