{{ config(partitions=[run_day()]) }}

{{ candle_rollup('HOUR', 'fct_quote_candles_1m') }}
