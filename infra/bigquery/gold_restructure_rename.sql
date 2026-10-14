-- Gold restructure (ADR-034): renames the tables whose rows carry over. A rename is metadata
-- only and bills nothing. gold_product_hourly is not renamed, since fct_product_hourly is
-- built fresh with three more columns; dbt recreates the view and the table functions.
--   source deploy.env.sh && GOLD=gold envsubst < infra/bigquery/gold_restructure_rename.sql | bq query --location=us-central1 --use_legacy_sql=false
-- The script goes in on stdin: passed as an argument, its leading comment reads as a flag.
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_products` RENAME TO dim_products;
ALTER TABLE `${PROJECT_ID}.${GOLD}.int_trading_regime` RENAME TO dim_trading_regime;
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_product_patterns` RENAME TO product_patterns;
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_quote_candles_1m` RENAME TO fct_quote_candles_1m;
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_quote_candles_1h` RENAME TO fct_quote_candles_1h;
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_quote_candles_1d` RENAME TO fct_quote_candles_1d;
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_market_hourly` RENAME TO fct_market_hourly;
ALTER TABLE `${PROJECT_ID}.${GOLD}.int_margin_runs` RENAME TO fct_margin_runs;
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_product_priors` RENAME TO product_priors;
ALTER TABLE `${PROJECT_ID}.${GOLD}.gold_flips_hourly` RENAME TO flips_hourly;
