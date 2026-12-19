"""Does weather explain what the model gets wrong over a whole innings?

The outcome model has no weather input. For every IPL innings in the chosen
seasons, compare actual runs (and wickets) with the model's expected runs
(and wickets) from its per-ball probabilities, then regress the innings-level
errors on the innings weather, separately for first innings and chases, and
for afternoon and evening starts. A real dew effect would show as chases in
the evening scoring above expectation when the air is close to saturation.

    python weather_check.py --artifacts work/holdout_wf --since 2018
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from data_pipeline import OUTCOMES, prepare_deliveries
from engine import Conditions, Context
from probability import empirical_matrix
from simulator import default_era, load_artifacts

RUNS = np.array([{"0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "6": 6, "W": 0, "WD": 1, "NB": 1, "LB": 1, "B": 1}[o] for o in OUTCOMES], float)
WEATHER = ["humidity", "dew_spread", "temp", "wind"]


def ols(y: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    X = np.column_stack([np.ones(len(X)), X])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    sigma2 = resid @ resid / max(1, len(y) - X.shape[1])
    se = np.sqrt(np.diag(sigma2 * np.linalg.inv(X.T @ X)))
    return beta[1:], se[1:]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=Path("work/holdout_wf"))
    parser.add_argument("--data", type=Path, default=Path("Data/ipl_cricsheet.csv"))
    parser.add_argument("--since", type=int, default=2018)
    parser.add_argument("--model", default="xgboost")
    parser.add_argument("--out", type=Path, default=Path("work/weather_check.json"))
    args = parser.parse_args()

    frame = prepare_deliveries(pd.read_csv(args.data, low_memory=False), context=True)
    frame = frame[frame["date"].dt.year >= args.since].reset_index(drop=True)
    meta, _, models = load_artifacts("modern", root=args.artifacts)
    era = default_era(meta)
    ctx = Context(models, meta, args.model, Conditions(impact_era=era["impact_era"], env_rpo=era["env_rpo"]))
    probabilities = ctx.model_probabilities(frame, empirical_matrix(models.get("baseline_prior", {}), frame))
    frame["exp_runs"] = probabilities @ RUNS
    frame["exp_wkts"] = probabilities[:, OUTCOMES.index("W")]
    innings = frame.groupby(["match_id", "innings"]).agg(
        runs=("runs_total", "sum"), exp_runs=("exp_runs", "sum"), wkts=("_wicket", "sum"), exp_wkts=("exp_wkts", "sum"),
        balls=("valid_ball", "sum"), season=("date", lambda d: d.dt.year.iloc[0]),
        **{c: (c, "first") for c in WEATHER + ["day_game"]},
    ).reset_index().dropna(subset=WEATHER)
    innings["run_err"] = innings["runs"] - innings["exp_runs"]
    innings["wkt_err"] = innings["wkts"] - innings["exp_wkts"]
    results = {}
    for (inn, day), g in innings.groupby(["innings", "day_game"]):
        key = f"innings {int(inn)}, {'afternoon' if day == 1 else 'evening'}"
        X = ((g[WEATHER] - innings[WEATHER].mean()) / innings[WEATHER].std()).to_numpy()
        entry = {"innings": int(len(g)), "mean_run_error": round(float(g["run_err"].mean()), 2)}
        for target in ("run_err", "wkt_err"):
            beta, se = ols(g[target].to_numpy(), X)
            entry[target] = {w: {"per_sd": round(float(b), 3), "t": round(float(b / s), 2)} for w, b, s in zip(WEATHER, beta, se)}
        results[key] = entry
        print(key, json.dumps(entry))
    # does the mean gap between evening chases and evening first innings move with humidity?
    args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
