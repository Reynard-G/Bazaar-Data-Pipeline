-- One volume row per quote row, so a candle's volume is never silently missing an interval.
SELECT quotes.quote_rows, volume.volume_rows
FROM (SELECT COUNT(*) AS quote_rows FROM {{ ref('stg_quotes') }} WHERE dt = {{ run_day() }}) AS quotes
CROSS JOIN (SELECT COUNT(*) AS volume_rows FROM {{ ref('int_traded_volume') }} WHERE dt = {{ run_day() }}) AS volume
WHERE quotes.quote_rows != volume.volume_rows
