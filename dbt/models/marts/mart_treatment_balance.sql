-- Readmission by treatment arm (home health vs routine discharge): the raw, unadjusted
-- contrast that the uplift model then refines.
select
    home_health,
    count(*) as encounters,
    count(distinct patient_nbr) as patients,
    sum(readmit_30d) as readmissions_30d,
    avg(cast(readmit_30d as double)) as readmit_30d_rate,
    avg(cast(time_in_hospital as double)) as mean_time_in_hospital,
    avg(cast(patient_is_repeat as double)) as repeat_patient_share
from {{ ref('mart_readmission_cohort') }}
group by home_health
