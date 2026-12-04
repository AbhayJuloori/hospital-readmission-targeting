"""Train the readmission risk model and evaluate it on patients it never saw.

Run from the repo root: python -m src.train_risk
Writes api/models/risk_model.pkl, feature_cols.pkl and risk_metrics.json.

The split is grouped by patient_nbr: an encounter-level split put 35% of test
encounters' patients in train as well, which inflated the held-out metrics.
"""
import json
import pickle
from pathlib import Path

from sklearn.model_selection import GroupShuffleSplit

from src.preprocessing import clean, engineer_features, get_model_arrays, load_raw
from src.risk_model import compute_baseline_targeting, evaluate_risk_model, train_risk_model

MODEL_DIR = Path(__file__).resolve().parents[1] / "api" / "models"


def main(seed: int = 42) -> dict:
    df = clean(load_raw())
    X, y, _ = get_model_arrays(df)
    patients = engineer_features(df)["patient_nbr"].loc[X.index]

    train_idx, test_idx = next(
        GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=seed).split(X, y, patients)
    )
    tr, te = X.index[train_idx], X.index[test_idx]

    model = train_risk_model(X.loc[tr], y.loc[tr])
    result = {
        "n_train": int(len(tr)),
        "n_test": int(len(te)),
        "shared_patients": int(len(set(patients.loc[tr]) & set(patients.loc[te]))),
        **evaluate_risk_model(model, X.loc[te], y.loc[te]),
        "captured_at_k": compute_baseline_targeting(model, X.loc[te], y.loc[te]),
    }

    with (MODEL_DIR / "risk_model.pkl").open("wb") as f:
        pickle.dump(model, f)
    with (MODEL_DIR / "feature_cols.pkl").open("wb") as f:
        pickle.dump(list(X.columns), f)
    (MODEL_DIR / "risk_metrics.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
