-- The funnel must end at the cohort size and never remove a negative number of rows.
select *
from {{ ref('mart_cohort_rules') }}
where rows_removed < 0
   or (step = 4 and rows_after <> (select count(*) from {{ ref('mart_readmission_cohort') }}))
