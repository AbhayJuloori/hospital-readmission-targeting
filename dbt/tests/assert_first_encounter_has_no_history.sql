-- A patient's first cohort encounter must carry no history: any row returned is a leak from a
-- later encounter into an earlier one.
select encounter_id
from {{ ref('mart_readmission_cohort') }}
where patient_prior_encounters = 0
  and (
      patient_prior_30d_readmissions <> 0
      or patient_prior_any_readmissions <> 0
      or patient_prior_home_health <> 0
      or patient_prior_inpatient_sum <> 0
      or patient_last_30d_readmission <> 0
      or patient_last_home_health <> 0
      or patient_last_inpatient <> 0
      or patient_encounter_gap_log <> 0
  )
