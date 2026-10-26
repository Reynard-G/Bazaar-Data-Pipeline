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
SELECT
  band_start AS time,
  CONCAT(parity, '|', mayor) AS mayor,
  REPLACE(mayor, ' ', '_') AS mayor_page,
  -- perks are missing only for terms seeded before elections were fetched
  CONCAT('Perks: ', IFNULL(mayor_perks, 'unknown')) AS perks_line,
  IF(minister IS NULL, 'No minister', CONCAT('Minister ', minister, IFNULL(CONCAT(': ', minister_perk), ''))) AS minister_line,
  REPLACE(IFNULL(minister, mayor), ' ', '_') AS minister_page
FROM bands
UNION ALL
SELECT MAX(band_end), NULL, NULL, NULL, NULL, NULL FROM bands
ORDER BY time
