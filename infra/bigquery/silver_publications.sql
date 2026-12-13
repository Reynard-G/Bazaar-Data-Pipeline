-- Apply after the first successful marked build and before enabling the Gold gate.
-- This separate definition leaves the five existing external tables untouched.
CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.silver.publications` (
  dt DATE, status STRING, quotes INT64, snapshots INT64, dim_products INT64,
  exceptions INT64, rejects INT64, election INT64
)
WITH CONNECTION `${PROJECT_ID}.us-central1.silver-lake`
OPTIONS (
  format = 'NEWLINE_DELIMITED_JSON',
  uris = ['gs://${BUCKET}/silver/publications/*.json']
);
