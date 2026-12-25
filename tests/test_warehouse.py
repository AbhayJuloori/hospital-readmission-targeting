import importlib.util
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("warehouse", REPO / "scripts" / "warehouse.py")
warehouse = importlib.util.module_from_spec(spec)
spec.loader.exec_module(warehouse)


def test_raw_frame_keeps_file_text_and_order(tmp_path):
    csv = tmp_path / "d.csv"
    csv.write_text("encounter_id,A1Cresult,glyburide-metformin\n2,None,No\n1,?,Up\n")
    raw = warehouse.raw_frame(csv)
    assert list(raw.columns) == ["_source_row", "encounter_id", "a1cresult", "glyburide_metformin"]
    assert raw["a1cresult"].tolist() == ["None", "?"]  # cleaning is dbt's job, not the loader's
    assert raw["_source_row"].tolist() == [0, 1]


def _cohort(n=3):
    frame = pd.DataFrame({"encounter_id": np.arange(n)})
    for col in warehouse.TEXT_COLUMNS:
        frame[col] = ["a", None, "b"][:n]
    for col in warehouse.NUMERIC_COLUMNS:
        frame[col] = np.arange(n, dtype=float)
    return frame


def test_compare_matches_nulls_and_flags_differences():
    mart = _cohort()
    ref = _cohort().rename(columns={"a1c_result": "A1Cresult"})
    assert warehouse.compare(mart, ref)["equal"]

    off = ref.copy()
    off.loc[2, "patient_prior_30d_rate"] += 0.5
    off.loc[1, "race"] = "Unknown"
    result = warehouse.compare(mart, off)
    assert not result["equal"]
    assert result["text_mismatches"] == {"race": 1}
    assert result["numeric_max_abs_error"]["patient_prior_30d_rate"] == pytest.approx(0.5)

    assert warehouse.compare(mart.iloc[:2], ref)["missing_in_dbt"] == 1


@pytest.mark.skipif(
    shutil.which("dbt") is None or not warehouse.RAW_CSV.exists(),
    reason="needs dbt-duckdb and data/raw/diabetic_data.csv",
)
def test_dbt_duckdb_cohort_equals_pandas_pipeline(tmp_path, monkeypatch):
    monkeypatch.setenv("CARETARGET_DBT_DB", str(tmp_path / "ct.duckdb"))
    warehouse.load_duckdb(warehouse.raw_frame())
    subprocess.run(
        ["dbt", "build", "--profiles-dir", ".", "--target-path", str(tmp_path / "target")],
        cwd=warehouse.DBT_DIR,
        check=True,
        capture_output=True,
    )
    result = warehouse.compare(
        warehouse.read_duckdb("mart_readmission_cohort"), warehouse.pandas_reference()
    )
    assert result["dbt_rows"] == 73_136
    assert result["equal"], result
