SELECT product_id, source_timestamp, instant_buys, instant_sells
FROM {{ ref('int_traded_volume') }}
WHERE dt = {{ run_day() }}
  AND (instant_buys < 0 OR instant_sells < 0)
