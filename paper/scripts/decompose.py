"""Where does per-ball skill come from? Nested walk-forward models.

For each season s in 2024-2026, three gradient-boosted models with the
shipped hyperparameters are trained on IPL deliveries before s (recency
weighted, five-year half-life) and scored on every delivery of s:

  state:    match situation only (innings, over, balls left, score, wickets,
            target, required rate, batter's runs and balls so far, position)
  context:  state + venue, toss decision, batter hand, bowler type
  identity: context + batter, bowler, batting team, bowling team

    python paper/scripts/decompose.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import data_pipeline  # noqa: E402
import train_models  # noqa: E402
from common import RESULTS  # noqa: E402
from data_pipeline import OUTCOMES, prepare_deliveries  # noqa: E402

STATE = ["innings", "over", "legal_ball", "balls_bowled", "balls_remaining", "team_runs", "team_wicket", "wickets_remaining",
         "current_run_rate", "batter_runs", "batter_balls", "batter_strike_rate", "target", "runs_required", "required_run_rate",
         "rate_pressure", "bat_pos", "phase"]
CONTEXT = ["venue", "toss_decision", "batter_hand", "bowler_kind"]
IDENTITY = ["batting_team", "bowling_team", "batter", "bowler"]
SETS = {"state": STATE, "context": STATE + CONTEXT, "identity": STATE + CONTEXT + IDENTITY}


def fit_predict(train: pd.DataFrame, test: pd.DataFrame, features: list[str], reference: pd.Timestamp) -> np.ndarray:
    cat_all = set(data_pipeline.CAT_FEATURES)
    train_models.NUM_FEATURES = [f for f in features if f not in cat_all]
    train_models.CAT_FEATURES = [f for f in features if f in cat_all]
    train_models.FEATURES = train_models.NUM_FEATURES + train_models.CAT_FEATURES
    model = train_models.train_candidates(seed=7)["xgboost"]
    weights = train_models.recency_weights(train, reference)
    model.fit(train[train_models.FEATURES], train["outcome"], classifier__sample_weight=weights)
    return train_models.align_probabilities(model, test)


def main() -> None:
    frame = prepare_deliveries(pd.read_csv(ROOT / "Data" / "ipl_cricsheet.csv", low_memory=False))
    out_rows = []
    for season in (2024, 2025, 2026):
        start = pd.Timestamp(f"{season}-01-01")
        train = frame[frame["date"] < start]
        test = frame[frame["date"].dt.year == season]
        y = test["outcome"].map({o: i for i, o in enumerate(OUTCOMES)}).to_numpy()
        table = pd.DataFrame({"season": season, "match_id": test["match_id"].to_numpy(), "y": y})
        for name, features in SETS.items():
            p = fit_predict(train, test, features, train["date"].max())
            table[name] = -np.log(np.clip(p[np.arange(len(p)), y], 1e-15, 1))
            print(season, name, round(float(table[name].mean()), 5), flush=True)
        out_rows.append(table)
    pd.concat(out_rows, ignore_index=True).to_parquet(RESULTS / "decompose_losses.parquet", index=False)


if __name__ == "__main__":
    main()
