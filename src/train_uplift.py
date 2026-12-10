"""Train the T-learner and evaluate uplift on patients it never saw.

Run from the repo root: python -m src.train_uplift
Writes api/models/t_learner.pkl, uplift_scores.pkl (all trimmed rows), qini_data.pkl (held-out).

Caveat: treatment is home-health discharge chosen by clinicians, not randomized. Propensity
trimming limits extrapolation, but unmeasured confounding remains, so uplift is an
observational estimate, not a causal effect.
"""
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit

from src.payer_report import payer_tables
from src.preprocessing import clean, engineer_features, get_model_arrays, load_raw
from src.uplift_model import (
    compute_auuc,
    compute_qini,
    predict_uplift_t_learner,
    qini_coefficient,
    train_t_learner,
    trim_propensity,
)

MODEL_DIR = Path(__file__).resolve().parents[1] / "api" / "models"


def main(seed: int = 42) -> dict:
    df = clean(load_raw())
    X, y, treatment = get_model_arrays(df)
    patients = engineer_features(df)["patient_nbr"].loc[X.index]

    # Split by patient first, then fit the propensity model on training patients only and trim
    # both sides with it, so held-out patients influence neither the outcome nor propensity models.
    train_idx, test_idx = next(
        GroupShuffleSplit(n_splits=1, test_size=0.3, random_state=seed).split(X, y, patients)
    )
    X_t, t_t, y_t, _ = trim_propensity(X, treatment, y, fit_index=X.index[train_idx])
    groups = patients.loc[X_t.index]
    tr = X.index[train_idx].intersection(X_t.index)
    te = X.index[test_idx].intersection(X_t.index)

    model_treated, model_control = train_t_learner(X_t.loc[tr], y_t.loc[tr], t_t.loc[tr])
    test_uplift = predict_uplift_t_learner(model_treated, model_control, X_t.loc[te])
    fractions, qini = compute_qini(test_uplift, y_t.loc[te], t_t.loc[te])

    # Bootstrap the held-out Qini coefficient over patients.
    rng = np.random.default_rng(seed)
    te_frame = pd.DataFrame(
        {"u": test_uplift, "y": y_t.loc[te].to_numpy(), "t": t_t.loc[te].to_numpy(), "g": groups.loc[te].to_numpy()}
    )
    unique_g = te_frame["g"].unique()
    by_g = te_frame.groupby("g").indices
    boot = []
    for _ in range(200):
        pick = np.concatenate([by_g[g] for g in rng.choice(unique_g, len(unique_g))])
        b = te_frame.iloc[pick]
        bx, bq = compute_qini(b["u"].to_numpy(), b["y"], b["t"])
        boot.append(qini_coefficient(bx, bq))

    all_uplift = predict_uplift_t_learner(model_treated, model_control, X_t)
    result = {
        "n_trimmed": int(len(X_t)),
        "n_train": int(len(tr)),
        "n_test": int(len(te)),
        "test_treated": int(t_t.loc[te].sum()),
        "auuc": compute_auuc(fractions, qini),
        "qini_coefficient": qini_coefficient(fractions, qini),
        "qini_coefficient_ci95": [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))],
        "prevented_per_treated_if_all_targeted": float(qini[-1]),
        "mean_uplift_all": float(all_uplift.mean()),
        "share_auto_enroll": float((all_uplift > 0.15).mean()),
        "share_review": float(((all_uplift > 0.05) & (all_uplift <= 0.15)).mean()),
    }

    with (MODEL_DIR / "t_learner.pkl").open("wb") as f:
        pickle.dump((model_treated, model_control), f)
    with (MODEL_DIR / "uplift_scores.pkl").open("wb") as f:
        pickle.dump(all_uplift, f)
    with (MODEL_DIR / "qini_data.pkl").open("wb") as f:
        pickle.dump({"fractions": fractions, "qini": qini, "auuc": result["auuc"]}, f)
    (MODEL_DIR / "uplift_metrics.json").write_text(json.dumps(result, indent=2))

    # Tiers and observed outcomes by payer on held-out patients only
    scored = pd.DataFrame({
        "payer_code": df.loc[te, "payer_code"].fillna("Missing").replace("?", "Missing").astype(str).to_numpy(),
        "uplift": test_uplift, "treated": t_t.loc[te].astype(int).to_numpy(),
        "readmitted": y_t.loc[te].astype(int).to_numpy()})
    for name, table in payer_tables(scored).items():
        table.to_csv(MODEL_DIR / f"{name}.csv", index=False)
        print(f"\n{name}\n{table.round(4).to_string(index=False)}")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
