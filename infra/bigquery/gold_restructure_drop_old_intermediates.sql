-- Gold restructure (ADR-034), prod only: drops the intermediates left in gold once the first
-- nightly has built into the intermediate dataset.
--   source deploy.env.sh && envsubst < infra/bigquery/gold_restructure_drop_old_intermediates.sql | bq query --location=us-central1 --use_legacy_sql=false
DROP TABLE `${PROJECT_ID}.gold.int_weekly_total_resets`;
DROP TABLE `${PROJECT_ID}.gold.int_rolloff_windows`;
DROP TABLE `${PROJECT_ID}.gold.int_traded_volume`;
DROP TABLE `${PROJECT_ID}.gold.int_top_of_book_hourly`;
