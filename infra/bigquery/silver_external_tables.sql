-- BigLake tables over silver: every silver table except rejects (design doc 3.3.1, ADR-025).
-- Run from the repository root:
--   source deploy.env.sh && envsubst < infra/bigquery/silver_external_tables.sql | bq query --location=us-central1 --use_legacy_sql=false
-- Rerun it whenever silver gains a table or a column: a table's schema is read from the
-- Parquet files when it is created. Partition columns are declared rather than detected, so
-- dt is a DATE in every table. Each URI starts at dt= and ends in .parquet: Spark leaves a
-- _SUCCESS file at each table's root and, while writing or after a killed write, its files
-- under .spark-staging-<job>/, which a bare * after the table name would also match. No
-- metadata cache: refreshing one bills query bytes, and a stale one would hide a day silver
-- has just rebuilt.
CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.silver.quotes`
WITH PARTITION COLUMNS (dt DATE)
WITH CONNECTION `${PROJECT_ID}.us-central1.silver-lake`
OPTIONS (
  format = 'PARQUET',
  uris = ['gs://${BUCKET}/silver/quotes/dt=*.parquet'],
  hive_partition_uri_prefix = 'gs://${BUCKET}/silver/quotes',
  require_hive_partition_filter = TRUE
);

CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.silver.depth`
WITH PARTITION COLUMNS (dt DATE, hr INT64)
WITH CONNECTION `${PROJECT_ID}.us-central1.silver-lake`
OPTIONS (
  format = 'PARQUET',
  uris = ['gs://${BUCKET}/silver/depth/dt=*.parquet'],
  hive_partition_uri_prefix = 'gs://${BUCKET}/silver/depth',
  require_hive_partition_filter = TRUE
);

CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.silver.snapshots`
WITH PARTITION COLUMNS (dt DATE)
WITH CONNECTION `${PROJECT_ID}.us-central1.silver-lake`
OPTIONS (
  format = 'PARQUET',
  uris = ['gs://${BUCKET}/silver/snapshots/dt=*.parquet'],
  hive_partition_uri_prefix = 'gs://${BUCKET}/silver/snapshots',
  require_hive_partition_filter = TRUE
);

CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.silver.dim_products`
WITH PARTITION COLUMNS (dt DATE)
WITH CONNECTION `${PROJECT_ID}.us-central1.silver-lake`
OPTIONS (
  format = 'PARQUET',
  uris = ['gs://${BUCKET}/silver/dim_products/dt=*.parquet'],
  hive_partition_uri_prefix = 'gs://${BUCKET}/silver/dim_products',
  require_hive_partition_filter = TRUE
);

CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.silver.exceptions`
WITH PARTITION COLUMNS (dt DATE)
WITH CONNECTION `${PROJECT_ID}.us-central1.silver-lake`
OPTIONS (
  format = 'PARQUET',
  uris = ['gs://${BUCKET}/silver/exceptions/dt=*.parquet'],
  hive_partition_uri_prefix = 'gs://${BUCKET}/silver/exceptions',
  require_hive_partition_filter = TRUE
);

CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.silver.election`
WITH PARTITION COLUMNS (dt DATE)
WITH CONNECTION `${PROJECT_ID}.us-central1.silver-lake`
OPTIONS (
  format = 'PARQUET',
  uris = ['gs://${BUCKET}/silver/election/dt=*.parquet'],
  hive_partition_uri_prefix = 'gs://${BUCKET}/silver/election',
  require_hive_partition_filter = TRUE
);
