WITH changes AS (
  SELECT
    mayor_name,
    minister_name,
    perks,
    valid_from,
    valid_to,
    IF(mayor_name IS DISTINCT FROM LAG(mayor_name) OVER (ORDER BY valid_from), 1, 0) AS starts_term
  FROM `gold.dim_trading_regime`
),
numbered AS (
  SELECT *, SUM(starts_term) OVER (ORDER BY valid_from) AS term_number FROM changes
),
terms AS (
  SELECT
    term_number,
    ANY_VALUE(mayor_name) AS mayor,
    ARRAY_AGG(minister_name IGNORE NULLS ORDER BY valid_from DESC LIMIT 1)[SAFE_OFFSET(0)] AS minister,
    ARRAY_AGG(perks IGNORE NULLS ORDER BY valid_from DESC LIMIT 1)[SAFE_OFFSET(0)] AS perks,
    MIN(valid_from) AS term_start,
    IF(COUNTIF(valid_to IS NULL) > 0, NULL, MAX(valid_to)) AS term_end
  FROM numbered
  GROUP BY term_number
),
bands AS (
  SELECT
    IF(MOD(term_number, 2) = 0, 'even', 'odd') AS parity,
    mayor,
    minister,
    (SELECT STRING_AGG(REGEXP_REPLACE(perk, r'^MAYOR: ', ''), ', ')
     FROM UNNEST(SPLIT(perks, ', ')) AS perk WHERE STARTS_WITH(perk, 'MAYOR: ')) AS mayor_perks,
    (SELECT STRING_AGG(REGEXP_REPLACE(perk, r'^MINISTER: ', ''), ', ')
     FROM UNNEST(SPLIT(perks, ', ')) AS perk WHERE STARTS_WITH(perk, 'MINISTER: ')) AS minister_perk,
    term_start,
    GREATEST(term_start, $__timeFrom()) AS band_start,
    LEAST(COALESCE(term_end, $__timeTo()), $__timeTo()) AS band_end
  FROM terms
  WHERE mayor IS NOT NULL
    AND term_start < $__timeTo()
    AND (term_end IS NULL OR term_end > $__timeFrom())
)
SELECT point.time, parity, point.in_office
FROM bands, UNNEST([
  STRUCT(band_start AS time, 1 AS in_office),
  STRUCT(TIMESTAMP_SUB(band_end, INTERVAL 1 SECOND), 1),
  -- the explicit null ends the band; without it Grafana joins it to the same parity's next term
  STRUCT(band_end, NULL)
]) AS point
ORDER BY time
