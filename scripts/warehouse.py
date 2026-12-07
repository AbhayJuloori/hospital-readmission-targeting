"""Stage the encounter data in a warehouse and build the cohort with dbt (DuckDB or Snowflake).

    python scripts/warehouse.py load --target duckdb            # CSV -> raw.diabetic_encounters
    (cd dbt && dbt build --profiles-dir .)                      # seeds, staging, marts, tests
    python scripts/warehouse.py parity --target duckdb          # dbt cohort vs src/preprocessing

    python scripts/warehouse.py load --target snowflake         # CSV -> CARETARGET.RAW
    (cd dbt && dbt build --target snowflake --profiles-dir .)
    python scripts/warehouse.py evidence --output docs/warehouse/snowflake

The raw table is the file as text (column names lower-cased, '-' as '_', plus _source_row), so
every cleaning rule lives in dbt where it is tested. `parity` checks the dbt cohort against the
pandas pipeline the models train on: same encounters, same target, treatment and history features.

Snowflake connection values come only from the environment, the same variables the dbt
`snowflake` target reads: SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PRIVATE_KEY_FILE (key-pair
auth; the key must live outside the repository), optional SNOWFLAKE_ROLE, SNOWFLAKE_WAREHOUSE and
CARETARGET_SNOWFLAKE_DATABASE. `evidence` keeps proof of the run after the account is gone: the
cohort funnel and treatment balance as pulled from Snowflake, the parity result, the dbt run
results and the Snowflake query IDs of that dbt build. The account identifier and user are not
written.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
RAW_CSV = REPO / "data" / "raw" / "diabetic_data.csv"
DBT_DIR = REPO / "dbt"
QUERY_TAG = "caretarget_dbt"
TOLERANCE = 1e-9

# mart column -> column of src/preprocessing.engineer_features(clean(load_raw()))
TEXT_COLUMNS = {
    "race": "race",
    "gender": "gender",
    "age": "age",
    "payer_code": "payer_code",
    "medical_specialty": "medical_specialty",
    "diag_1": "diag_1",
    "diag_2": "diag_2",
    "diag_3": "diag_3",
    "max_glu_serum": "max_glu_serum",
    "a1c_result": "A1Cresult",
    "readmitted": "readmitted",
}
NUMERIC_COLUMNS = {
    "patient_nbr": "patient_nbr",
    "discharge_disposition_id": "discharge_disposition_id",
    "time_in_hospital": "time_in_hospital",
    "num_medications": "num_medications",
    "number_inpatient": "number_inpatient",
    "readmit_30d": "readmit_30d",
    "home_health": "home_health",
    "patient_prior_encounters": "patient_prior_encounters",
    "patient_is_repeat": "patient_is_repeat",
    "patient_prior_30d_readmissions": "patient_prior_30d_readmissions",
    "patient_prior_any_readmissions": "patient_prior_any_readmissions",
    "patient_last_30d_readmission": "patient_last_30d_readmission",
    "patient_prior_home_health": "patient_prior_home_health",
    "patient_last_home_health": "patient_last_home_health",
    "patient_prior_inpatient_sum": "patient_prior_inpatient_sum",
    "patient_last_inpatient": "patient_last_inpatient",
    "patient_prior_emergency_sum": "patient_prior_emergency_sum",
    "patient_prior_time_sum": "patient_prior_time_sum",
    "patient_prior_30d_rate": "patient_prior_30d_rate",
    "patient_encounter_gap_log": "patient_encounter_gap_log",
}


def raw_frame(path: Path = RAW_CSV) -> pd.DataFrame:
    """The CSV exactly as written, every value as text, plus its file order."""
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    raw.columns = [c.lower().replace("-", "_") for c in raw.columns]
    raw.insert(0, "_source_row", np.arange(len(raw), dtype=np.int64))
    return raw


def pandas_reference() -> pd.DataFrame:
    """The cohort and features exactly as the training code builds them."""
    sys.path.insert(0, str(REPO))
    from src.preprocessing import clean, engineer_features, load_raw, make_target, make_treatment

    engineered = engineer_features(clean(load_raw()))
    engineered["readmit_30d"] = make_target(engineered)
    engineered["home_health"] = make_treatment(engineered)
    return engineered


def compare(mart: pd.DataFrame, reference: pd.DataFrame) -> dict:
    """Match the dbt cohort to the pandas cohort on encounter_id, column by column."""
    mart = mart.rename(columns=str.lower).set_index("encounter_id").sort_index()
    ref = reference.set_index("encounter_id").sort_index()
    shared = mart.index.intersection(ref.index)
    result = {
        "dbt_rows": int(len(mart)),
        "pandas_rows": int(len(ref)),
        "missing_in_dbt": int(len(ref.index.difference(mart.index))),
        "extra_in_dbt": int(len(mart.index.difference(ref.index))),
        "text_mismatches": {},
        "numeric_max_abs_error": {},
    }
    for mart_col, ref_col in TEXT_COLUMNS.items():
        # pandas treats None != None as True, so missing values get one sentinel on both sides
        a = mart.loc[shared, mart_col].astype(object).fillna("<null>")
        b = ref.loc[shared, ref_col].astype(object).fillna("<null>")
        bad = int((a != b).sum())
        if bad:
            result["text_mismatches"][mart_col] = bad
    for mart_col, ref_col in NUMERIC_COLUMNS.items():
        a = pd.to_numeric(mart.loc[shared, mart_col]).astype(float).to_numpy()
        b = pd.to_numeric(ref.loc[shared, ref_col]).astype(float).to_numpy()
        result["numeric_max_abs_error"][mart_col] = float(np.max(np.abs(a - b))) if len(a) else 0.0
    worst = max(result["numeric_max_abs_error"].values(), default=0.0)
    result["columns_compared"] = len(TEXT_COLUMNS) + len(NUMERIC_COLUMNS)
    result["equal"] = bool(
        result["missing_in_dbt"] == 0
        and result["extra_in_dbt"] == 0
        and not result["text_mismatches"]
        and worst <= TOLERANCE
    )
    return result


# ---------------------------------------------------------------- DuckDB


def duckdb_path() -> Path:
    path = Path(os.environ.get("CARETARGET_DBT_DB", "target/caretarget.duckdb"))
    return path if path.is_absolute() else DBT_DIR / path


def load_duckdb(raw: pd.DataFrame) -> int:
    import duckdb

    path = duckdb_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(path)) as con:
        con.execute("create schema if not exists raw")
        con.register("raw_df", raw)
        con.execute("create or replace table raw.diabetic_encounters as select * from raw_df")
        return con.execute("select count(*) from raw.diabetic_encounters").fetchone()[0]


def read_duckdb(table: str) -> pd.DataFrame:
    import duckdb

    with duckdb.connect(str(duckdb_path()), read_only=True) as con:
        return con.execute(f"select * from main.{table}").df()


# ---------------------------------------------------------------- Snowflake


def _database() -> str:
    return os.environ.get("CARETARGET_SNOWFLAKE_DATABASE", "CARETARGET")


def connect():
    import snowflake.connector

    missing = [
        v
        for v in ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_PRIVATE_KEY_FILE")
        if not os.environ.get(v)
    ]
    if missing:
        raise SystemExit(f"set {', '.join(missing)} in the environment")
    key = Path(os.environ["SNOWFLAKE_PRIVATE_KEY_FILE"]).expanduser().resolve()
    if key.is_relative_to(REPO):
        raise SystemExit("the Snowflake private key must live outside the repository")
    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        authenticator="SNOWFLAKE_JWT",
        private_key_file=str(key),
        role=os.environ.get("SNOWFLAKE_ROLE", "ACCOUNTADMIN"),
        warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
    )


def load_snowflake(raw: pd.DataFrame) -> int:
    from snowflake.connector.pandas_tools import write_pandas

    db = _database()
    with connect() as conn:
        cur = conn.cursor()
        cur.execute(f"create database if not exists {db}")
        cur.execute(f"create schema if not exists {db}.RAW")
        upper = raw.rename(columns=str.upper)
        ok, _, rows, _ = write_pandas(
            conn,
            upper,
            "DIABETIC_ENCOUNTERS",
            database=db,
            schema="RAW",
            auto_create_table=True,
            overwrite=True,
            quote_identifiers=False,
        )
        if not ok:
            raise SystemExit("write_pandas reported a failed load")
        return int(rows)


def read_snowflake(conn, table: str) -> pd.DataFrame:
    cur = conn.cursor()
    cur.execute(f"select * from {_database()}.ANALYTICS.{table}")
    frame = cur.fetch_pandas_all()
    frame.columns = [c.lower() for c in frame.columns]
    return frame


def dbt_query_history(conn, invocation_id: str) -> pd.DataFrame:
    cur = conn.cursor()
    cur.execute(
        f"""
        select query_id, query_type, execution_status, start_time,
               total_elapsed_time as elapsed_ms, rows_produced
        from table({_database()}.information_schema.query_history(result_limit => 10000))
        where query_tag = %s and query_text ilike %s
        order by start_time
        """,
        (QUERY_TAG, f"%{invocation_id}%"),
    )
    frame = cur.fetch_pandas_all()
    frame.columns = [c.lower() for c in frame.columns]
    return frame


def dbt_results() -> dict:
    path = DBT_DIR / "target" / "run_results.json"
    if not path.exists():
        raise SystemExit("no dbt/target/run_results.json: run dbt build --target snowflake first")
    run = json.loads(path.read_text())
    statuses: dict[str, int] = {}
    for node in run["results"]:
        statuses[node["status"]] = statuses.get(node["status"], 0) + 1
    return {
        "invocation_id": run["metadata"]["invocation_id"],
        "dbt_version": run["metadata"]["dbt_version"],
        "generated_at": run["metadata"]["generated_at"],
        "elapsed_seconds": round(run["elapsed_time"], 2),
        "nodes": len(run["results"]),
        "statuses": statuses,
    }


def evidence(output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    results = dbt_results()
    with connect() as conn:
        cur = conn.cursor()
        cur.execute("select current_version(), current_region()")
        version, region = cur.fetchone()
        cohort = read_snowflake(conn, "MART_READMISSION_COHORT")
        rules = read_snowflake(conn, "MART_COHORT_RULES").sort_values("step")
        balance = read_snowflake(conn, "MART_TREATMENT_BALANCE").sort_values("home_health")
        cur.execute(f"select count(*) from {_database()}.RAW.DIABETIC_ENCOUNTERS")
        raw_rows = cur.fetchone()[0]
        history = dbt_query_history(conn, results["invocation_id"])

    parity = compare(cohort, pandas_reference())
    rules.to_csv(output / "mart_cohort_rules.csv", index=False)
    balance.to_csv(output / "mart_treatment_balance.csv", index=False)
    history.to_csv(output / "dbt_query_history.csv", index=False)
    summary = {
        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "snowflake_version": version,
        "snowflake_region": region,
        "raw_table": f"{_database()}.RAW.DIABETIC_ENCOUNTERS",
        "raw_rows": int(raw_rows),
        "cohort_table": f"{_database()}.ANALYTICS.MART_READMISSION_COHORT",
        "cohort_rows": int(len(cohort)),
        "dbt_run": results,
        "dbt_queries_logged": int(len(history)),
        "parity_with_pandas": parity,
    }
    (output / "run_summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("load", "parity"):
        p = sub.add_parser(name)
        p.add_argument("--target", choices=["duckdb", "snowflake"], default="duckdb")
    ev = sub.add_parser("evidence")
    ev.add_argument("--output", type=Path, default=REPO / "docs" / "warehouse" / "snowflake")
    args = parser.parse_args()

    if args.command == "load":
        raw = raw_frame()
        rows = load_duckdb(raw) if args.target == "duckdb" else load_snowflake(raw)
        print(f"loaded {rows:,} rows into raw.diabetic_encounters ({args.target})")
    elif args.command == "parity":
        if args.target == "duckdb":
            cohort = read_duckdb("mart_readmission_cohort")
        else:
            with connect() as conn:
                cohort = read_snowflake(conn, "MART_READMISSION_COHORT")
        result = compare(cohort, pandas_reference())
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result["equal"] else 1)
    else:
        print(json.dumps(evidence(args.output), indent=2, default=str))


if __name__ == "__main__":
    main()
