{{ config(partitions=[run_day()]) }}

{{ candle_rollup('DAY', 'gold_quote_candles_1h') }}
