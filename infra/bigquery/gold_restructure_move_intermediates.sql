-- Gold restructure (ADR-034), prod only: copies the four intermediates into their own dataset,
-- which bazaar-grafana cannot read. A copy bills nothing and keeps partitioning and
-- clustering. The originals in gold go with gold_restructure_drop_old_intermediates.sql.
--   source deploy.env.sh && envsubst < infra/bigquery/gold_restructure_move_intermediates.sql | bq query --location=us-central1 --use_legacy_sql=false
CREATE TABLE `${PROJECT_ID}.intermediate.int_weekly_total_resets` COPY `${PROJECT_ID}.gold.int_weekly_total_resets`;
CREATE TABLE `${PROJECT_ID}.intermediate.int_rolloff_windows` COPY `${PROJECT_ID}.gold.int_rolloff_windows`;
CREATE TABLE `${PROJECT_ID}.intermediate.int_traded_volume` COPY `${PROJECT_ID}.gold.int_traded_volume`;
CREATE TABLE `${PROJECT_ID}.intermediate.int_top_of_book_hourly` COPY `${PROJECT_ID}.gold.int_top_of_book_hourly`;
