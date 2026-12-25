-- How many encounters each cohort rule removes, so the 101,766 -> cohort funnel is auditable.
with staged as (
    select * from {{ ref('stg_encounters') }}
),

deduped as (
    select *
    from staged
    qualify row_number() over (partition by encounter_id order by source_row) = 1
),

alive as (
    select * from deduped where discharge_disposition_id not in (11, 13, 14, 19, 20, 21)
),

steps as (
    select 1 as step, 'raw encounters' as rule, (select count(*) from staged) as rows_after
    union all
    select 2, 'first row per encounter_id', (select count(*) from deduped)
    union all
    select 3, 'drop deaths and hospice discharges', (select count(*) from alive)
    union all
    select 4, 'keep discharges home or home with home health',
        (select count(*) from {{ ref('mart_readmission_cohort') }})
)

select
    step,
    rule,
    rows_after,
    coalesce(lag(rows_after) over (order by step) - rows_after, 0) as rows_removed
from steps
