# gold

The dbt project for the gold layer on BigQuery. Silver is read through BigLake external
tables in the `silver` dataset. dbt writes views and seeds to `staging`, and from Phase 4.3
tables to `gold`. Under the default `dev` target everything goes to `dbt_dev` instead, whose
tables expire after 7 days.

## Setup

```bash
python3 -m venv gold/.venv
gold/.venv/bin/pip install -r gold/requirements.txt
gcloud auth application-default login
```

dbt impersonates the `bazaar-dbt` service account, so the signed-in user needs
`roles/iam.serviceAccountTokenCreator` on it. No key file exists.

## Running

From the repository root, with `PROJECT_ID` set:

```bash
export DBT_PROJECT_DIR=gold DBT_PROFILES_DIR=gold
gold/.venv/bin/dbt build --vars '{day: "2026-09-28"}'                  # dev
gold/.venv/bin/dbt build --target prod --vars '{day: "2026-09-28"}'
```

Every run names the UTC day it builds. A day that silver has not finished fails
`quotes_day_is_complete`, and every staging view, with everything built on them, is
skipped. The gate is a test on `silver.quotes`, so it runs only when the selection includes
that source: build the whole project or select `source:silver+`. A selection such as
`--select stg_quotes+` leaves the gate out and builds whatever day it is given.
