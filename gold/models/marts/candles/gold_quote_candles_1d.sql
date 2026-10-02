{{ config(partitions=[run_day()]) }}

{{ candle_rollup('DAY') }}
