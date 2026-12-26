-- The gold layer's datasets and bazaar-dbt's access to them (design doc 3.3.1, ADR-025).
-- Run from the repository root once bazaar-dbt exists:
--   source deploy.env.sh && envsubst < infra/bigquery/datasets.sql | bq query --location=us-central1 --use_legacy_sql=false
-- The script goes in on stdin: passed as an argument, its leading comment reads as a flag.
-- CREATE SCHEMA IF NOT EXISTS leaves an existing dataset's options alone, so changing one
-- takes an ALTER SCHEMA. gold's billing model cannot change again for 14 days once set.
CREATE SCHEMA IF NOT EXISTS `${PROJECT_ID}.silver`
OPTIONS (
  location = 'us-central1',
  description = 'BigLake external tables over gs://${BUCKET}/silver/, created by infra/bigquery/silver_external_tables.sql rather than dbt.'
);

CREATE SCHEMA IF NOT EXISTS `${PROJECT_ID}.staging`
OPTIONS (location = 'us-central1', description = 'dbt staging views and seeds.');

CREATE SCHEMA IF NOT EXISTS `${PROJECT_ID}.gold`
OPTIONS (
  location = 'us-central1',
  storage_billing_model = 'PHYSICAL',
  max_time_travel_hours = 48,
  description = 'dbt gold tables.'
);

CREATE SCHEMA IF NOT EXISTS `${PROJECT_ID}.dbt_dev`
OPTIONS (
  location = 'us-central1',
  default_table_expiration_days = 7,
  description = 'Every dbt model under the dev target.'
);

CREATE SCHEMA IF NOT EXISTS `${PROJECT_ID}.intermediate`
OPTIONS (
  location = 'us-central1',
  storage_billing_model = 'PHYSICAL',
  max_time_travel_hours = 48,
  description = 'dbt intermediate tables: steps toward gold that no dashboard reads.'
);

GRANT `roles/bigquery.dataViewer` ON SCHEMA `${PROJECT_ID}.silver`
TO 'serviceAccount:bazaar-dbt@${PROJECT_ID}.iam.gserviceaccount.com';

GRANT `roles/bigquery.dataEditor` ON SCHEMA `${PROJECT_ID}.staging`
TO 'serviceAccount:bazaar-dbt@${PROJECT_ID}.iam.gserviceaccount.com';

GRANT `roles/bigquery.dataEditor` ON SCHEMA `${PROJECT_ID}.gold`
TO 'serviceAccount:bazaar-dbt@${PROJECT_ID}.iam.gserviceaccount.com';

GRANT `roles/bigquery.dataEditor` ON SCHEMA `${PROJECT_ID}.dbt_dev`
TO 'serviceAccount:bazaar-dbt@${PROJECT_ID}.iam.gserviceaccount.com';

GRANT `roles/bigquery.dataEditor` ON SCHEMA `${PROJECT_ID}.intermediate`
TO 'serviceAccount:bazaar-dbt@${PROJECT_ID}.iam.gserviceaccount.com';

GRANT `roles/bigquery.dataViewer` ON SCHEMA `${PROJECT_ID}.gold`
TO 'serviceAccount:bazaar-grafana@${PROJECT_ID}.iam.gserviceaccount.com';

GRANT `roles/bigquery.dataViewer` ON SCHEMA `${PROJECT_ID}.ops`
TO 'serviceAccount:bazaar-dbt@${PROJECT_ID}.iam.gserviceaccount.com';

GRANT `roles/bigquery.dataViewer` ON SCHEMA `${PROJECT_ID}.gold`
TO 'serviceAccount:bazaar-web@${PROJECT_ID}.iam.gserviceaccount.com';
