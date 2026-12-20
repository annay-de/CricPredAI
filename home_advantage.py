"""Is there a home advantage beyond what the model already knows?

    python home_advantage.py

The model's pre-match win chances (artifacts/evaluation/backtest_matches.csv,
from models that never saw the season) already include the players and the
ground's own scoring pattern. If teams still win more at home than those
chances say, the leftover is a home advantage. A team's home ground in a
season is the ground where it played most often that season.

Tested two ways on 2024-2026:
1. mean residual for the home side (won minus predicted), with a bootstrap
   confidence interval over matches;
2. a home shift in log-odds fitted on 2024-2025 and checked on 2026: does it
   lower the log loss on the unseen season?

Writes artifacts/evaluation/home_advantage.json. The auction offers a home
advantage only if both tests support it.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

from data_pipeline import canonicalize_team, canonicalize_venue

ROOT = Path(__file__).resolve().parent


def homes_by_season(raw: pd.DataFrame) -> dict:
    games = raw.drop_duplicates("match_id")[["match_id", "date", "venue", "batting_team", "bowling_team"]].copy()
    games["season"] = games["date"].str[:4].astype(int)
    games["venue"] = games["venue"].map(canonicalize_venue)
    rows = pd.concat([games[["season", "venue", "batting_team"]].set_axis(["season", "venue", "team"], axis=1),
                      games[["season", "venue", "bowling_team"]].set_axis(["season", "venue", "team"], axis=1)])
    rows["team"] = rows["team"].map(canonicalize_team)
    counts = rows.groupby(["season", "team", "venue"]).size().reset_index(name="n")
    best = counts.sort_values("n").groupby(["season", "team"]).tail(1)
    return {(int(r.season), r.team): r.venue for r in best.itertuples()}


def main() -> None:
    raw = pd.read_csv(ROOT / "Data" / "ipl_cricsheet.csv", usecols=["match_id", "date", "venue", "batting_team", "bowling_team"], dtype=str)
    venue_of = raw.drop_duplicates("match_id").set_index("match_id")["venue"].map(canonicalize_venue)
    homes = homes_by_season(raw)
    bt = pd.read_csv(ROOT / "artifacts" / "evaluation" / "backtest_matches.csv")
    bt = bt.dropna(subset=["first_won"])
    bt = bt[bt["first_won"].isin([0, 1])].copy()
    bt["venue"] = bt["match_id"].map(venue_of)
    bt["first_home"] = [homes.get((s, canonicalize_team(t))) == v for s, t, v in zip(bt["season"], bt["first"], bt["venue"])]
    bt["second_home"] = [homes.get((s, canonicalize_team(t))) == v for s, t, v in zip(bt["season"], bt["second"], bt["venue"])]
    one = bt[bt["first_home"] != bt["second_home"]].copy()
    one["home_won"] = np.where(one["first_home"], one["first_won"], 1 - one["first_won"])
    one["home_p"] = np.where(one["first_home"], one["p_first"], 1 - one["p_first"])
    one["resid"] = one["home_won"] - one["home_p"]

    rng = np.random.default_rng(7)
    boots = [rng.choice(one["resid"].values, len(one)).mean() for _ in range(5000)]
    low, high = np.percentile(boots, [2.5, 97.5])

    def logloss(p, y):
        p = np.clip(p, 1e-6, 1 - 1e-6)
        return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))

    def shifted(p, shift):
        logit = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6)))
        return 1 / (1 + np.exp(-(logit + shift)))

    train, test = one[one["season"] < 2026], one[one["season"] == 2026]
    fit = minimize_scalar(lambda s: logloss(shifted(train["home_p"].values, s), train["home_won"].values),
                          bounds=(-1.5, 1.5), method="bounded")
    base_test = logloss(test["home_p"].values, test["home_won"].values)
    home_test = logloss(shifted(test["home_p"].values, fit.x), test["home_won"].values)
    supported = bool(low > 0 and home_test < base_test)
    out = {
        "matches_with_one_home_side": int(len(one)),
        "home_won_share": round(float(one["home_won"].mean()), 3),
        "home_predicted_share": round(float(one["home_p"].mean()), 3),
        "mean_residual": round(float(one["resid"].mean()), 4),
        "residual_95_interval": [round(float(low), 4), round(float(high), 4)],
        "fitted_shift_logit_2024_25": round(float(fit.x), 4),
        "log_loss_2026_without": round(base_test, 4),
        "log_loss_2026_with_shift": round(home_test, 4),
        "supported": supported,
        "verdict": ("a home advantage beyond the ground and the players holds on the unseen season" if supported else
                    "no home advantage beyond the ground and the players: the interval includes zero or the shift "
                    "did not help on the unseen season, so the auction does not add one"),
    }
    path = ROOT / "artifacts" / "evaluation" / "home_advantage.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
