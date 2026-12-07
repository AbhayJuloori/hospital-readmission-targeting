-- The modelling cohort of src/preprocessing.clean, plus the patient-history features of
-- src/preprocessing._add_patient_history that only look at earlier encounters.
-- Rules, in order: keep the first file row per encounter_id; drop deaths and hospice
-- (discharge 11, 13, 14, 19, 20, 21); keep discharges home (1) or home with home health (6).
with deduped as (
    select *
    from {{ ref('stg_encounters') }}
    qualify row_number() over (partition by encounter_id order by source_row) = 1
),

cohort as (
    select *
    from deduped
    where discharge_disposition_id not in (11, 13, 14, 19, 20, 21)
      and discharge_disposition_id in (1, 6)
),

flagged as (
    select
        *,
        case when readmitted = '<30' then 1 else 0 end as readmit_30d,
        case when readmitted <> 'NO' then 1 else 0 end as readmit_any,
        case when discharge_disposition_id = 6 then 1 else 0 end as home_health
    from cohort
),

{#- Snowflake has no named WINDOW clause and refuses a frame on lag/row_number, so the two
    window specs are spelled out once here. -#}
{%- set by_patient = "partition by patient_nbr order by encounter_id" -%}
{%- set running = by_patient ~ " rows between unbounded preceding and current row" -%}

history as (
    select
        *,
        row_number() over ({{ by_patient }}) - 1 as patient_prior_encounters,
        sum(readmit_30d) over ({{ running }}) - readmit_30d as patient_prior_30d_readmissions,
        sum(readmit_any) over ({{ running }}) - readmit_any as patient_prior_any_readmissions,
        coalesce(lag(readmit_30d) over ({{ by_patient }}), 0) as patient_last_30d_readmission,
        sum(home_health) over ({{ running }}) - home_health as patient_prior_home_health,
        coalesce(lag(home_health) over ({{ by_patient }}), 0) as patient_last_home_health,
        sum(number_inpatient) over ({{ running }}) - number_inpatient
            as patient_prior_inpatient_sum,
        coalesce(lag(number_inpatient) over ({{ by_patient }}), 0) as patient_last_inpatient,
        sum(number_emergency) over ({{ running }}) - number_emergency
            as patient_prior_emergency_sum,
        sum(time_in_hospital) over ({{ running }}) - time_in_hospital as patient_prior_time_sum,
        encounter_id - lag(encounter_id) over ({{ by_patient }}) as encounter_gap
    from flagged
)

select
    h.encounter_id,
    h.patient_nbr,
    coalesce(h.race, 'Unknown') as race,
    h.gender,
    h.age,
    h.admission_type_id,
    adm_type.description as admission_type,
    h.discharge_disposition_id,
    disp.description as discharge_disposition,
    h.admission_source_id,
    adm_src.description as admission_source,
    h.time_in_hospital,
    h.payer_code,
    h.medical_specialty,
    h.num_lab_procedures,
    h.num_procedures,
    h.num_medications,
    h.number_outpatient,
    h.number_emergency,
    h.number_inpatient,
    coalesce(h.diag_1, '0') as diag_1,
    coalesce(h.diag_2, '0') as diag_2,
    coalesce(h.diag_3, '0') as diag_3,
    h.number_diagnoses,
    h.max_glu_serum,
    h.a1c_result,
    h.insulin,
    h.change_flag,
    h.diabetes_med,
    h.readmitted,
    h.readmit_30d,
    h.home_health,
    h.patient_prior_encounters,
    case when h.patient_prior_encounters > 0 then 1 else 0 end as patient_is_repeat,
    h.patient_prior_30d_readmissions,
    h.patient_prior_any_readmissions,
    h.patient_last_30d_readmission,
    h.patient_prior_home_health,
    h.patient_last_home_health,
    h.patient_prior_inpatient_sum,
    h.patient_last_inpatient,
    h.patient_prior_emergency_sum,
    h.patient_prior_time_sum,
    coalesce(
        cast(h.patient_prior_30d_readmissions as double)
        / nullif(h.patient_prior_encounters, 0),
        0
    ) as patient_prior_30d_rate,
    ln(1 + greatest(coalesce(h.encounter_gap, 0), 0)) as patient_encounter_gap_log
from history as h
left join {{ ref('admission_type') }} as adm_type
    on h.admission_type_id = adm_type.admission_type_id
left join {{ ref('discharge_disposition') }} as disp
    on h.discharge_disposition_id = disp.discharge_disposition_id
left join {{ ref('admission_source') }} as adm_src
    on h.admission_source_id = adm_src.admission_source_id
