-- Payloads on either side of the first term change collected. The calendar must place each
-- inside the term of the election it names. 515's last payload came 7 minutes before the
-- predicted change and 516's first 53 minutes after, so this pins the start to within the
-- hour the hourly fetch can resolve.
WITH observed AS (
  SELECT 515 AS election_year, TIMESTAMP '2026-09-27 05:03:10.415+00' AS source_timestamp
  UNION ALL SELECT 515, TIMESTAMP '2026-09-29 23:08:10.407+00'
  UNION ALL SELECT 516, TIMESTAMP '2026-09-30 00:08:10.425+00'
)
SELECT election_year, source_timestamp
FROM observed
WHERE source_timestamp < {{ skyblock_term_start('election_year') }}
  OR source_timestamp >= {{ skyblock_term_start('election_year + 1') }}
