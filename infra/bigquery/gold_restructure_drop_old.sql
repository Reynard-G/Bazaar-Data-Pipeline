-- Gold restructure (ADR-034): drops what the restructure replaced, once the compare and the
-- dashboards pass. gold keeps 48 hours of time travel, so a dropped table can still be
-- restored. table_function_probe only ever existed in dev.
--   source deploy.env.sh && GOLD=gold envsubst < infra/bigquery/gold_restructure_drop_old.sql | bq query --location=us-central1 --use_legacy_sql=false
DROP VIEW IF EXISTS `${PROJECT_ID}.${GOLD}.gold_margin_episodes`;
DROP TABLE FUNCTION IF EXISTS `${PROJECT_ID}.${GOLD}.flip_mart_as_of`;
DROP TABLE FUNCTION IF EXISTS `${PROJECT_ID}.${GOLD}.gold_product_patterns_local`;
DROP TABLE FUNCTION IF EXISTS `${PROJECT_ID}.${GOLD}.table_function_probe`;
DROP TABLE IF EXISTS `${PROJECT_ID}.${GOLD}.top_margin_pct`;
DROP TABLE IF EXISTS `${PROJECT_ID}.${GOLD}.top_margin_coins`;
DROP TABLE IF EXISTS `${PROJECT_ID}.${GOLD}.top_margin_x_demand`;
DROP TABLE IF EXISTS `${PROJECT_ID}.${GOLD}.top_demand`;
DROP TABLE IF EXISTS `${PROJECT_ID}.${GOLD}.top_movers`;
DROP TABLE IF EXISTS `${PROJECT_ID}.${GOLD}.gold_product_hourly`;
