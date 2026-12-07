-- One row per file row. Text columns: '?' (the file's missing marker) and 'None' (lab not
-- measured) become null, matching src/preprocessing.load_raw, which reads both as missing.
-- weight is dropped (97% missing), as in src/preprocessing.clean. The loader lower-cases file
-- column names, so A1Cresult arrives as a1cresult and diabetesMed as diabetesmed.
select
    cast(_source_row as integer) as source_row,
    cast(encounter_id as integer) as encounter_id,
    cast(patient_nbr as integer) as patient_nbr,
    cast(admission_type_id as integer) as admission_type_id,
    cast(discharge_disposition_id as integer) as discharge_disposition_id,
    cast(admission_source_id as integer) as admission_source_id,
    cast(time_in_hospital as integer) as time_in_hospital,
    cast(num_lab_procedures as integer) as num_lab_procedures,
    cast(num_procedures as integer) as num_procedures,
    cast(num_medications as integer) as num_medications,
    cast(number_outpatient as integer) as number_outpatient,
    cast(number_emergency as integer) as number_emergency,
    cast(number_inpatient as integer) as number_inpatient,
    cast(number_diagnoses as integer) as number_diagnoses,
    {{ clean_text('race') }} as race,
    {{ clean_text('gender') }} as gender,
    {{ clean_text('age') }} as age,
    {{ clean_text('payer_code') }} as payer_code,
    {{ clean_text('medical_specialty') }} as medical_specialty,
    {{ clean_text('diag_1') }} as diag_1,
    {{ clean_text('diag_2') }} as diag_2,
    {{ clean_text('diag_3') }} as diag_3,
    {{ clean_text('max_glu_serum') }} as max_glu_serum,
    {{ clean_text('a1cresult') }} as a1c_result,
    {{ clean_text('insulin') }} as insulin,
    {{ clean_text('metformin') }} as metformin,
    {{ clean_text('change') }} as change_flag,
    {{ clean_text('diabetesmed') }} as diabetes_med,
    {{ clean_text('readmitted') }} as readmitted
from {{ source('raw', 'diabetic_encounters') }}
