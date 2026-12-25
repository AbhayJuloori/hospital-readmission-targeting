# CareTarget: Hospital Readmission Intervention Targeting

**Live demo:** [caretarget-hgz0dl2zw-abhayjulooris-projects.vercel.app](https://caretarget-hgz0dl2zw-abhayjulooris-projects.vercel.app) &nbsp;·&nbsp; **API:** [yawningfold-caretarget-api.hf.space/health](https://yawningfold-caretarget-api.hf.space/health)

> Most readmission programs ask *"who's sickest?"*, then send nurses to patients who would have been fine anyway. CareTarget asks *"who actually benefits from intervention?"* That's a different question, and it requires a different model.

---

## The Problem

U.S. hospitals pay **$500M+ annually** in HRRP penalties for preventable readmissions. Naive solutions target highest-risk patients, but high-risk patients are often already complex cases where intervention has little marginal impact. A patient readmitting regardless of what you do is wasted capacity.

Uplift modeling reframes the question: among all patients, who will *respond* to a home-health intervention and not readmit as a result?

---

## What This Project Does

| Layer | What it solves |
|-------|---------------|
| **Risk model** | XGBoost baseline: who is likely to readmit? |
| **Uplift model** | T-learner causal model: who *benefits* from intervention? |
| **Decision layer** | Gray Zone tiering (AUTO-ENROLL / REVIEW / STANDARD) under a fixed budget |
| **Survival analysis** | Cox PH model ranking readmission timing (the data has only <30 days, >30 days or none) |
| **Fairness audit** | Enrollment rates and uplift distributions by race, flagging disparities |
| **Dashboard** | Interactive Next.js app backed by a live FastAPI model server |

---

## Model Performance

| Metric | Value |
|--------|-------|
| Risk AUC (held-out patients) | 0.679 |
| Risk Brier score | 0.084 (well-calibrated) |
| Precision@10% | 0.254 |
| Uplift Qini coefficient (held-out patients) | 0.002–0.010 across 6 patient splits; 95% CI excludes 0 in 5 of 6 |
| Cox PH c-index (held-out patients) | 0.658 |

Training data: **73,136 encounters** from the UCI Diabetes 130-US Hospitals dataset (1999–2008), filtered to routine and home-health discharges. Risk and Cox metrics come from `python -m src.train_risk` and `python -m src.survival_model`: 80/20 split by patient (seed 42), 14,580 test encounters, no patient on both sides (`api/models/risk_metrics.json`).

*Correction (2026-12):* the earlier risk numbers (AUC 0.689, Precision@10% 0.276) came from an encounter-level split where 34% of test encounters belonged to patients also in train, and the Cox c-index of 0.662 was scored on its own training rows. The numbers above replace them.

---

## Methodology

### 1. Risk Model
XGBoost with 584 features: numeric vitals, one-hot diagnosis codes (ICD-9 chapters + 3-digit prefixes), medication changes, payer/specialty, and **patient history features** (prior 30-day readmissions, cumulative inpatient history, encounter gaps). Trained with logloss objective; no `scale_pos_weight` to preserve calibration.

### 2. Uplift Model (T-Learner)
Treatment = home-health discharge (disposition code 6). Propensity trimming [0.05, 0.95] using XGBoost propensity model on pre-treatment covariates (discharge column excluded to avoid perfect separation). Separate XGBoost models for treated and control groups, trained without class reweighting (uplift is a difference of probabilities, so both must stay calibrated) and without the discharge-disposition columns that define treatment. **Uplift = P(readmit | control) − P(readmit | treated)**: positive means home health is expected to prevent a readmission.

Evaluation (`python -m src.train_uplift`, results in `api/models/uplift_metrics.json`): encounters are split 70/30 by patient first, so no patient is in both sets; the propensity model used for trimming is fit on training patients only, and 57,568 encounters remain after trimming. On the 17,205 held-out encounters of the default split, the Qini coefficient is 0.0095, 95% bootstrap CI 0.006 to 0.014 (200 patient-level resamples). That split is the strongest of six: `python -m src.uplift_seeds` (`api/models/uplift_seed_sensitivity.json`) gives 0.0020 to 0.0095 across patient-split seeds 0–4 and 42, with the CI above zero in 5 of 6. The ranking signal is small and depends on the split; the earlier single figure (0.008, CI 0.004–0.011) came from another library environment and is not reproduced with xgboost 3.2 and scikit-learn 1.9. Targeting everyone does not help: observed home-health patients readmit more than comparable routine discharges (−0.029 readmissions prevented per treated patient), which most likely reflects that clinicians send sicker patients to home health. Read uplift as an observational ranking signal, not a causal effect.

*Correction (2026-12):* the propensity model used for trimming was fit on all patients before the split; it is now fit on training patients only, which moved the Qini range from 0.001–0.007 to 0.002–0.010. Earlier versions also computed uplift as treated minus control risk, so the ranking put the patients home health helps least first, and the Qini curve mixed two normalizations. The published AUUC of 0.081 came from that code, on the same rows the models trained on. All three are fixed; the numbers above replace them.

### 3. Decision Layer
Three tiers:
- **AUTO-ENROLL**: uplift > 15%, schedule home visit before discharge (1.2% of trimmed encounters)
- **REVIEW**: uplift 5–15%, care-manager screens for social barriers (7.6%)
- **STANDARD**: uplift < 5%, standard protocol

Budget optimization: rank by uplift descending, fill budget greedily.


### Tiers by payer

`src/payer_report.py` builds two SQL summary tables (SQLite, over the held-out encounters of the
default split) that `src.train_uplift` writes to `api/models/tiers_by_payer.csv` and
`api/models/targeting_by_payer_tier.csv`. MC is Medicare and MD is Medicaid in the UCI data
dictionary; other codes are grouped as Other, and a missing code is its own row.

| payer | held-out encounters | auto-enroll | review | home health | readmit, home health | readmit, home |
|---|---|---|---|---|---|---|
| Missing | 6,544 | 0.6% | 7.2% | 21.5% | 12.1% | 10.5% |
| Medicare | 5,564 | 0.8% | 7.4% | 27.6% | 14.1% | 10.0% |
| Other | 4,546 | 1.4% | 7.0% | 18.9% | 10.9% | 8.8% |
| Medicaid | 551 | 1.3% | 9.4% | 17.1% | 18.1% | 11.8% |

Auto-enroll shares are 0.6% to 1.4%, a handful of encounters per payer (7 of 551 for Medicaid),
too few to compare payers. Readmission rates are observed, not causal: home-health patients readmit more in every
payer group, the same confounding noted above.

### 4. Fairness Audit
AUTO-ENROLL rates and uplift computed for all 73,136 encounters by race (`python -m src.fairness`). Enrollment rates range from 0.8% (Hispanic) to 2.3% (Other) and 2.2% (Asian), 1.2% for African American and 1.0% for Caucasian patients; the largest gap is about 1.9 percentage points including the Unknown group (0.4%), below the 15-point flag threshold. Mean uplift is negative in every group, consistent with the confounding noted above.

### 5. Warehouse cohort (dbt on DuckDB and Snowflake)
The cohort rules also live in a dbt project (`dbt/`) that runs unchanged on a local DuckDB file and on Snowflake. `scripts/warehouse.py load` stages `diabetic_data.csv` verbatim as text, so every cleaning rule is a tested SQL model:

- `stg_encounters` types each column and turns the file's `?` and `None` markers into nulls.
- `mart_readmission_cohort` dedupes by `encounter_id`, removes deaths and hospice, keeps discharges home or with home health, and adds the target, the treatment flag and prior-only patient history features. The history features use window functions over each patient's earlier encounters.
- `mart_cohort_rules` records the funnel: 101,766 raw rows, 0 duplicate encounters, 2,423 deaths and hospice removed, 26,207 other discharges removed, 73,136 in the cohort.
- `mart_treatment_balance` gives the unadjusted contrast: 30-day readmission is 12.7% after home health vs 9.3% after routine discharge. Home-health patients also stayed longer (5.4 vs 3.7 days), which is the confounding the uplift model has to handle.

39 dbt tests check required fields, unique encounters, accepted codes and seed relationships for the ID mappings. A singular test checks that a patient's first encounter carries no history. `scripts/warehouse.py parity` then matches the dbt cohort to `src/preprocessing` row for row. It compares 73,136 encounters on 31 columns, including every history feature, and finds 0 differences on both DuckDB and Snowflake.

The Snowflake run (dbt 1.12, 46 nodes in 8.4 s) is recorded in `docs/warehouse/snowflake/`: the run summary with parity, the funnel and balance marts as pulled from Snowflake, and the IDs of the 59 queries that build issued. The record stays valid after the trial account closes.

![Cohort funnel table in Snowsight](docs/warehouse/snowflake/snowsight_cohort_rules.jpg)

```bash
pip install dbt-duckdb duckdb            # add dbt-snowflake "snowflake-connector-python[pandas]" for Snowflake
python scripts/warehouse.py load --target duckdb
(cd dbt && dbt build --profiles-dir .)
python scripts/warehouse.py parity --target duckdb
```

---

## Stack

```
Backend          FastAPI + XGBoost + lifelines + scikit-learn
Frontend         Next.js 14 (App Router) + Tailwind CSS + Framer Motion + Recharts
Data             UCI Diabetes 130-US Hospitals (Clore et al., 2014)
Warehouse        dbt (DuckDB locally, Snowflake) for the cohort, with parity against pandas
Deploy           Vercel (frontend) + Render (API)
```

---

## Running Locally

**Backend** (Python 3.11 or later)
```bash
pip install -r requirements.txt pytest
uvicorn api.main:app --port 8000 --reload
```

**Frontend**
```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The frontend auto-connects to the API at `http://localhost:8000`.

---

## Project Structure

```
src/
  preprocessing.py    # Feature engineering (584 features, patient history)
  risk_model.py       # XGBoost risk model training + evaluation
  train_risk.py       # Train risk model on a patient split, write api/models artifacts
  uplift_model.py     # T-learner uplift model + Qini curve
  train_uplift.py     # Train T-learner, held-out Qini, write api/models artifacts
  survival_model.py   # Cox PH time-to-readmission model
  decision_layer.py   # Tier assignment + budget optimization
  fairness.py         # Enrollment parity + uplift audit by race
api/
  main.py             # FastAPI endpoints: /predict, /qini, /fairness, /budget
frontend/
  src/app/page.tsx    # Single-page dashboard
data/
  raw/diabetic_data.csv  # UCI Diabetes 130-US (not committed, download below)
```

**Download the dataset:**
```bash
mkdir -p data/raw
curl -L "https://archive.ics.uci.edu/ml/machine-learning-databases/00296/dataset_diabetes.zip" -o /tmp/diabetes.zip
unzip /tmp/diabetes.zip -d data/raw/
```

---

## Limitations

- Dataset covers 1999–2008; clinical patterns and treatment protocols have shifted
- Treatment assignment (home-health discharge) is observational; propensity trimming reduces but does not eliminate confounding
- No clinical notes, lab values, or social determinants, so the AUC ceiling is ~0.70 for tabular features alone
- Demo patients are synthetic profiles; do not use for clinical decisions
- The dataset has no readmission dates, only `<30`, `>30` and `NO`. The Cox model uses stand-in durations of 15, 45 and 90 days for those three outcomes, so its c-index measures how well it orders the three categories, not exact timing.
- The fairness audit and `/budget` score all 73,136 encounters, including those the uplift model trained on, so their uplift figures are in-sample. The held-out Qini numbers use models (propensity and outcome) fit on training patients only.

---

## Dataset

Clore, J., Cios, K., DeShazo, J., & Strack, B. (2014). *Diabetes 130-US Hospitals for Years 1999-2008* [Dataset]. UCI Machine Learning Repository. [https://doi.org/10.24432/C5230J](https://doi.org/10.24432/C5230J)
