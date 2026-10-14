-- Undoes gold_restructure_rename.sql and drops what the new image created, before
-- gold_restructure_drop_old.sql has run. In prod, also drop the intermediate dataset's copies:
--   bq rm -r -f -d ${PROJECT_ID}:intermediate
--   source deploy.env.sh && GOLD=gold envsubst < infra/bigquery/gold_restructure_rollback.sql | bq query --location=us-central1 --use_legacy_sql=false
ALTER TABLE `${PROJECT_ID}.${GOLD}.dim_products` RENAME TO gold_products;
ALTER TABLE `${PROJECT_ID}.${GOLD}.dim_trading_regime` RENAME TO int_trading_regime;
ALTER TABLE `${PROJECT_ID}.${GOLD}.product_patterns` RENAME TO gold_product_patterns;
ALTER TABLE `${PROJECT_ID}.${GOLD}.fct_quote_candles_1m` RENAME TO gold_quote_candles_1m;
ALTER TABLE `${PROJECT_ID}.${GOLD}.fct_quote_candles_1h` RENAME TO gold_quote_candles_1h;
ALTER TABLE `${PROJECT_ID}.${GOLD}.fct_quote_candles_1d` RENAME TO gold_quote_candles_1d;
ALTER TABLE `${PROJECT_ID}.${GOLD}.fct_market_hourly` RENAME TO gold_market_hourly;
ALTER TABLE `${PROJECT_ID}.${GOLD}.fct_margin_runs` RENAME TO int_margin_runs;
ALTER TABLE `${PROJECT_ID}.${GOLD}.product_priors` RENAME TO gold_product_priors;
ALTER TABLE `${PROJECT_ID}.${GOLD}.flips_hourly` RENAME TO gold_flips_hourly;
DROP TABLE IF EXISTS `${PROJECT_ID}.${GOLD}.fct_product_hourly`;
DROP VIEW IF EXISTS `${PROJECT_ID}.${GOLD}.fct_margin_episodes`;
DROP TABLE FUNCTION IF EXISTS `${PROJECT_ID}.${GOLD}.flips_as_of`;
DROP TABLE FUNCTION IF EXISTS `${PROJECT_ID}.${GOLD}.product_patterns_local`;
