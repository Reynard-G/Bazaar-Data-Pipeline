-- Gold restructure (ADR-034): fct_product_hourly, rebuilt fresh, against gold_product_hourly on
-- every column the old table has and every day, by the determinism rule: FLOAT64 within 1e-9
-- relative, everything else exactly. It passes when only_original, only_rebuilt and
-- differing are all 0.
--   source deploy.env.sh && GOLD=gold envsubst < infra/bigquery/gold_restructure_compare_hourly.sql | bq query --location=us-central1 --use_legacy_sql=false
DECLARE differs STRING DEFAULT (
  SELECT STRING_AGG(REPLACE(
    IF(
      data_type = 'FLOAT64',
      'COALESCE((original.{c} IS NULL) != (rebuilt.{c} IS NULL) OR ABS(original.{c} - rebuilt.{c}) > 1e-9 * GREATEST(ABS(original.{c}), ABS(rebuilt.{c})), FALSE)',
      'original.{c} IS DISTINCT FROM rebuilt.{c}'
    ),
    '{c}', column_name
  ), ' OR ')
  FROM `${PROJECT_ID}.${GOLD}.INFORMATION_SCHEMA.COLUMNS`
  WHERE table_name = 'gold_product_hourly'
);
EXECUTE IMMEDIATE REPLACE("""
  SELECT
    COUNTIF(original.present_) AS rows_original,
    COUNTIF(rebuilt.present_) AS rows_rebuilt,
    COUNTIF(rebuilt.present_ IS NULL) AS only_original,
    COUNTIF(original.present_ IS NULL) AS only_rebuilt,
    COUNTIF(original.present_ AND rebuilt.present_ AND ({differs})) AS differing
  FROM (SELECT *, TRUE AS present_ FROM `${PROJECT_ID}.${GOLD}.gold_product_hourly`) AS original
  FULL JOIN (SELECT *, TRUE AS present_ FROM `${PROJECT_ID}.${GOLD}.fct_product_hourly`) AS rebuilt
    ON original.product_id = rebuilt.product_id AND original.hour_start = rebuilt.hour_start
""", '{differs}', differs);
