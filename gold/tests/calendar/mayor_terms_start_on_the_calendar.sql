SELECT election_year, valid_from, {{ skyblock_term_start('election_year') }} AS predicted
FROM {{ ref('mayor_terms_before_collection') }}
WHERE boundary_source = 'calendar'
  AND valid_from != {{ skyblock_term_start('election_year') }}
