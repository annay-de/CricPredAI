"""Screen candidate features before a full retrain.

Trains the production XGBoost setup on IPL deliveries before a cutoff (with
the modern profile's recency weights) and scores per-ball log loss on the
season after it, with and without the candidate feature groups. A group is
kept only if it lowers log loss on both unseen seasons.

    python feature_screen.py --seasons 2025 2026
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import train_models as tm
from data_pipeline import CONTEXT_FEATURES, OUTCOMES, prepare_deliveries
from probability import outcome_log_loss

GROUPS = {
    "age": ["batter_age", "bowler_age"],
    "experience": ["batter_exp", "bowler_exp"],
    "weather": ["temp", "dew_point", "humidity", "wind", "dew_spread", "day_game"],
}
DROP_ALWAYS = ["impact_era", "env_rpo"]


def score(frame: pd.DataFrame, season: int, extra_num: list[str], seed: int = 42) -> float:
    cutoff = pd.Timestamp(f"{season}-01-01")
    train = frame[frame["date"] < cutoff]
    test = frame[frame["date"].dt.year == season]
    tm.set_features(DROP_ALWAYS + [c for c in CONTEXT_FEATURES if c not in extra_num])
    model = tm.train_candidates(seed)["xgboost"]
    weights = tm.recency_weights(train, train["date"].max())
    model.fit(train[tm.FEATURES], train["outcome"], classifier__sample_weight=weights)
    probabilities = tm.align_probabilities(model, test[tm.FEATURES])
    return float(outcome_log_loss(test["outcome"], probabilities))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("Data/ipl_cricsheet.csv"))
    parser.add_argument("--seasons", type=int, nargs="+", default=[2025, 2026])
    parser.add_argument("--out", type=Path, default=Path("work/feature_screen.json"))
    args = parser.parse_args()
    import data_pipeline

    data_pipeline.NUM_FEATURES[:] = [f for f in data_pipeline.NUM_FEATURES if f not in CONTEXT_FEATURES] + CONTEXT_FEATURES
    frame = prepare_deliveries(pd.read_csv(args.data, low_memory=False), context=True)
    results = {}
    variants = {"baseline": []} | {name: cols for name, cols in GROUPS.items()} | {"all": sum(GROUPS.values(), [])}
    for name, cols in variants.items():
        results[name] = {str(s): score(frame, s, cols) for s in args.seasons}
        print(name, {k: round(v, 5) for k, v in results[name].items()}, flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
