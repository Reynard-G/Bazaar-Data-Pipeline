-- Determinism (design doc 3.3.10): a gold day built twice from the same inputs must give the
-- same rows. Run in dbt_dev only, as four steps:
--   1. dbt build --vars '{day: "2026-09-21"}'
--   2. bq query --location=us-central1 --use_legacy_sql=false --parameter=step::snapshot --parameter=day:DATE:2026-09-21 < analysis/gold_determinism.sql
--   3. dbt build --vars '{day: "2026-09-21"}' again
--   4. bq query --location=us-central1 --use_legacy_sql=false --parameter=step::compare --parameter=day:DATE:2026-09-21 < analysis/gold_determinism.sql
-- Rows are matched on each relation's unique key. FLOAT64 columns may differ in their last bits,
-- since BigQuery adds floats in parallel in no fixed order, so they must agree within 1e-9
-- relative. Every other column must match exactly. A relation passes when is_identical.
DECLARE day DATE DEFAULT @day;
DECLARE relations ARRAY<STRUCT<name STRING, key_columns ARRAY<STRING>, kind STRING>> DEFAULT [
  ('int_weekly_total_resets', ['source_timestamp'], 'daily'),
  ('int_rolloff_windows', ['window_start'], 'daily'),
  ('int_traded_volume', ['product_id', 'source_timestamp'], 'daily'),
  ('int_top_of_book_hourly', ['product_id', 'hour_start'], 'daily'),
  ('fct_margin_runs', ['product_id', 'run_start_at'], 'daily'),
  ('fct_quote_candles_1m', ['product_id', 'bucket_start'], 'daily'),
  ('fct_quote_candles_1h', ['product_id', 'bucket_start'], 'daily'),
  ('fct_quote_candles_1d', ['product_id', 'bucket_start'], 'daily'),
  ('fct_product_hourly', ['product_id', 'hour_start'], 'daily'),
  ('fct_market_hourly', ['hour_start'], 'daily'),
  ('product_priors', ['product_id', 'margin_band'], 'daily'),
  ('flips_hourly', ['as_of', 'product_id'], 'daily'),
  ('fct_missed_snapshots', ['expected_at'], 'daily'),
  ('fct_pipeline_health_daily', ['dt'], 'daily'),
  ('dim_trading_regime', ['valid_from'], 'table'),
  ('dim_products', ['product_id'], 'table'),
  ('product_patterns', ['product_id', 'day_group', 'hour_of_day'], 'table'),
  ('fct_margin_episodes', ['episode_id'], 'view')
];
DECLARE day_filter STRING;
DECLARE join_on STRING;
DECLARE differs STRING;

IF @step = 'snapshot' THEN
  FOR relation IN (SELECT * FROM UNNEST(relations)) DO
    -- A copy job bills nothing; a view cannot be copied, so its rows are materialized.
    EXECUTE IMMEDIATE IF(
      relation.kind = 'view',
      FORMAT('CREATE OR REPLACE TABLE `dbt_dev.determinism_%s` AS SELECT * FROM `dbt_dev.%s`', relation.name, relation.name),
      FORMAT('CREATE OR REPLACE TABLE `dbt_dev.determinism_%s` COPY `dbt_dev.%s`', relation.name, relation.name)
    );
  END FOR;
  SELECT 'snapshot taken' AS result;
  RETURN;
END IF;

CREATE TEMP TABLE comparisons (
  relation STRING,
  rows_first INT64,
  rows_second INT64,
  only_first INT64,
  only_second INT64,
  differing INT64
);

FOR relation IN (SELECT * FROM UNNEST(relations)) DO
  SET day_filter = IF(relation.kind = 'daily', FORMAT("WHERE dt = DATE '%t'", day), '');
  SET join_on = (
    SELECT STRING_AGG(REPLACE('first.{c} = second.{c}', '{c}', key_column), ' AND ')
    FROM UNNEST(relation.key_columns) AS key_column
  );
  SET differs = (
    SELECT STRING_AGG(REPLACE(
      IF(
        data_type = 'FLOAT64',
        'COALESCE((first.{c} IS NULL) != (second.{c} IS NULL) OR ABS(first.{c} - second.{c}) > 1e-9 * GREATEST(ABS(first.{c}), ABS(second.{c})), FALSE)',
        'first.{c} IS DISTINCT FROM second.{c}'
      ),
      '{c}', column_name
    ), ' OR ')
    FROM dbt_dev.INFORMATION_SCHEMA.COLUMNS
    -- The first build's columns, so a column the second build adds is not compared.
    WHERE table_name = CONCAT('determinism_', relation.name)
  );
  EXECUTE IMMEDIATE REPLACE(REPLACE(REPLACE(REPLACE("""
    INSERT INTO comparisons
    SELECT
      '{name}',
      COUNTIF(first.present_),
      COUNTIF(second.present_),
      COUNTIF(second.present_ IS NULL),
      COUNTIF(first.present_ IS NULL),
      COUNTIF(first.present_ AND second.present_ AND ({differs}))
    FROM (SELECT *, TRUE AS present_ FROM `dbt_dev.determinism_{name}` {day_filter}) AS first
    FULL JOIN (SELECT *, TRUE AS present_ FROM `dbt_dev.{name}` {day_filter}) AS second
      ON {join_on}
  """, '{name}', relation.name), '{differs}', differs), '{day_filter}', day_filter), '{join_on}', join_on);
END FOR;

SELECT *, only_first + only_second + differing = 0 AS is_identical
FROM comparisons
ORDER BY is_identical, relation;
