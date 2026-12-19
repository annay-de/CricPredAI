"""How each outcome's rate moves when scoring moves, measured from data.

Several adjustments know only that scoring should be some ratio higher or
lower: a different era, the coming season's environment, a batter's record
against one bowling type, a head-to-head record. This module measures how
such a change spreads over dots, singles, twos, threes, fours and sixes.

- season: across IPL seasons, the slope of each outcome's log share on the
  log run rate (e.g. sixes rise faster than scoring, dots fall).
- batter / bowler: across players with enough balls, the slope of each
  outcome's log rate (relative to what the league gave in the seasons they
  played) on their log runs per ball relative to the same league baseline.

A run multiplier r then moves outcome o by r ** slope[o]. Wickets and extras
are left to their own ratios.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from data_pipeline import OUTCOMES

RUN_OUTCOMES = ["0", "1", "2", "3", "4", "6"]
RUN_VALUE = {"0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "6": 6}


def _slopes(log_rates: np.ndarray, log_scoring: np.ndarray, weights: np.ndarray) -> dict:
    x = log_scoring - np.average(log_scoring, weights=weights)
    out = {}
    for k, outcome in enumerate(RUN_OUTCOMES):
        y = log_rates[:, k] - np.average(log_rates[:, k], weights=weights)
        out[outcome] = round(float(np.sum(weights * x * y) / np.sum(weights * x * x)), 4)
    return out


def season_elasticity(season_freq: dict, season_environment: dict) -> dict:
    seasons = sorted(set(season_freq) & set(season_environment), key=int)
    rates = np.array([[max(1e-6, float(season_freq[s].get(o, 0.0))) for o in RUN_OUTCOMES] for s in seasons])
    rpo = np.array([float(season_environment[s]["rpo"]) for s in seasons])
    return _slopes(np.log(rates), np.log(rpo), np.ones(len(seasons)))


def player_elasticity(frame: pd.DataFrame, role: str, min_balls: int = 300) -> dict:
    """role: "batter" (runs off the bat per ball faced) or "bowler" (runs
    conceded per ball). Rates are relative to the league in the same seasons,
    so a player from a low-scoring era is not mistaken for a slow scorer."""
    legal = frame[frame["valid_ball"] == 1].copy()
    legal["season"] = legal["date"].dt.year
    legal["outcome"] = legal["outcome"].astype(str)
    league = legal.groupby("season")["outcome"].value_counts(normalize=True).unstack(fill_value=0.0)
    league = league.reindex(columns=RUN_OUTCOMES, fill_value=0.0)
    per_season = legal.groupby([role, "season"])["outcome"].value_counts().unstack(fill_value=0)
    per_season = per_season.reindex(columns=RUN_OUTCOMES, fill_value=0)
    balls = legal.groupby([role, "season"]).size()
    expected = league.reindex(balls.index.get_level_values("season")).to_numpy() * balls.to_numpy()[:, None]
    expected = pd.DataFrame(expected, index=balls.index, columns=RUN_OUTCOMES).groupby(level=0).sum()
    observed = per_season.groupby(level=0).sum()
    total = balls.groupby(level=0).sum()
    keep = total[total >= min_balls].index
    observed, expected, total = observed.loc[keep], expected.loc[keep], total.loc[keep]
    values = np.array([RUN_VALUE[o] for o in RUN_OUTCOMES], dtype=float)
    log_rates = np.log((observed.to_numpy() + 0.5) / (expected.to_numpy() + 0.5))
    log_scoring = np.log((observed.to_numpy() @ values) / (expected.to_numpy() @ values))
    return _slopes(log_rates, log_scoring, total.to_numpy().astype(float))


def shape_vector(elasticity: dict, run_ratio: float, wicket_ratio: float) -> np.ndarray:
    """Log multipliers over OUTCOMES for a run ratio and a wicket ratio."""
    values = np.zeros(len(OUTCOMES))
    run_log = float(np.log(max(run_ratio, 1e-6)))
    for k, outcome in enumerate(OUTCOMES):
        if outcome in elasticity:
            values[k] = float(elasticity[outcome]) * run_log
        elif outcome == "W":
            values[k] = float(np.log(max(wicket_ratio, 1e-6)))
    return values


def fit_all(frame: pd.DataFrame, season_freq: dict, season_environment: dict) -> dict:
    return {
        "season": season_elasticity(season_freq, season_environment),
        "batter": player_elasticity(frame, "batter"),
        "bowler": player_elasticity(frame, "bowler"),
    }
