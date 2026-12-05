"""Held-out Qini across patient-split seeds, so the README reports a range rather than one split.

Run from the repo root: python -m src.uplift_seeds
Writes api/models/uplift_seed_sensitivity.json, then retrains with the default seed so the saved
model artifacts match src.train_uplift.
"""
import contextlib
import io
import json
import platform

import sklearn
import xgboost

from src import train_uplift

SEEDS = [0, 1, 2, 3, 4, 42]


def main() -> dict:
    runs = []
    for seed in SEEDS:
        with contextlib.redirect_stdout(io.StringIO()):
            r = train_uplift.main(seed)
        runs.append({"seed": seed, "n_test": r["n_test"], "qini_coefficient": r["qini_coefficient"],
                     "qini_coefficient_ci95": r["qini_coefficient_ci95"]})
    with contextlib.redirect_stdout(io.StringIO()):
        train_uplift.main()  # leave the default-seed artifacts in place
    q = [r["qini_coefficient"] for r in runs]
    out = {"seeds": SEEDS, "runs": runs, "qini_min": min(q), "qini_max": max(q),
           "ci_excludes_zero": sum(r["qini_coefficient_ci95"][0] > 0 for r in runs),
           "versions": {"python": platform.python_version(), "xgboost": xgboost.__version__,
                        "scikit-learn": sklearn.__version__}}
    (train_uplift.MODEL_DIR / "uplift_seed_sensitivity.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "runs"}, indent=2))
    return out


if __name__ == "__main__":
    main()
