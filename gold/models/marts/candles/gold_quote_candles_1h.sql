{{ config(partitions=[run_day()]) }}

{{ candle_rollup('HOUR', 'gold_quote_candles_1m') }}
