{{ config(materialized='table_function', enabled=target.name != 'prod') }}

SELECT election_year, mayor_name
FROM {{ ref('mayor_terms_before_collection') }}
WHERE valid_from <= {{ as_of_time() }}
  AND {{ as_of_time() }} < valid_to
