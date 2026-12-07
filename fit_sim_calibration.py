"""Fit simulation-level multipliers for fours, sixes and wickets on one season.

Per-ball calibration does not guarantee that whole simulated innings look like
real ones. This runs the full engine on every match of a held-out season (real
XIs, real toss, pre-match bowling options) and scales the probabilities of
fours, sixes and wickets until simulated first innings match the real averages.
The result is checked on other seasons with evaluate_holdout.py --sim-calibration.

    python fit_sim_calibration.py --artifacts work/tune_wf --season 2025 --strengths work/s_wf2.json \
        --zip <ipl_json.zip> --out work/sim_calibration.json
"""
from __future__ import annotations

import argparse
import json
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

import evaluate_holdout as ev
from engine import Conditions, simulate_match_batch
from simulator import default_era, load_artifacts
from tune_layers import reference_rpo, season_frame


def season_means(frame, rosters, models, meta, era, sims) -> tuple[dict, dict]:
    predicted = {"4": [], "6": [], "W": []}
    actual = {"4": [], "6": [], "W": []}
    for match_id, match in frame.groupby("match_id", sort=False):
        roster = rosters.get(match_id)
        if roster is None or match["innings"].nunique() < 2:
            continue
        first = match[match["innings"] == 1]
        t1 = first["batting_team"].iloc[0]
        t2 = match[match["innings"] == 2]["batting_team"].iloc[0]
        a = ev.team_from_match(match, t1, roster["players"].get(t1, []), meta)
        b = ev.team_from_match(match, t2, roster["players"].get(t2, []), meta)
        toss = roster.get("toss") or {}
        if toss.get("winner") == t2 and toss.get("decision") == "field":
            winner, decision = t2, "field"
        else:
            winner, decision = t1, "bat"
        conditions = Conditions(venue=str(match["venue"].iloc[0]), toss_winner=winner, toss_decision=decision,
                                impact_rule=False, impact_era=era["impact_era"], env_rpo=era["env_rpo"])
        seed = 5_000_000 + 1000 * (zlib.crc32(str(match_id).encode()) % 100_000)
        batch = simulate_match_batch(a, b, models, meta, "xgboost", conditions, range(seed, seed + sims))
        predicted["4"].append(batch.first.bat_4s.sum(axis=1).mean())
        predicted["6"].append(batch.first.bat_6s.sum(axis=1).mean())
        predicted["W"].append(batch.first.wickets.mean())
        actual["4"].append((first["runs_batter"] == 4).sum())
        actual["6"].append((first["runs_batter"] == 6).sum())
        actual["W"].append(first["_wicket"].sum())
    return {k: float(np.mean(v)) for k, v in predicted.items()}, {k: float(np.mean(v)) for k, v in actual.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--strengths", type=Path, required=True)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=Path("Data/ipl_cricsheet.csv"))
    parser.add_argument("--sims", type=int, default=60)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile", default="modern")
    args = parser.parse_args()

    frame, holdout = season_frame(args.data, args.season)
    rosters = ev.match_rosters(args.zip, args.season)
    strengths = json.loads(args.strengths.read_text())
    meta, _, models = load_artifacts(args.profile, root=args.artifacts)
    meta = ev.add_season_tables(
        ev.apply_strengths(meta, strengths["strengths"], reference_rpo(frame, pd.Timestamp(f"{args.season}-01-01")),
                           strengths.get("class_bias")),
        frame, args.season,
    )
    era = default_era(meta, args.season)
    multipliers = {"4": 1.0, "6": 1.0, "W": 1.0}
    history = []
    for round_index in range(args.rounds):
        meta["sim_calibration"] = dict(multipliers)
        predicted, actual = season_means(holdout, rosters, models, meta, era, args.sims)
        history.append({"multipliers": dict(multipliers), "predicted": predicted, "actual": actual})
        print(history[-1], flush=True)
        for key in multipliers:
            multipliers[key] = round(multipliers[key] * actual[key] / max(1e-6, predicted[key]), 4)
    payload = dict(multipliers)
    args.out.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    (args.out.with_suffix(".history.json")).write_text(json.dumps(history, indent=1), encoding="utf-8")
    print("final", payload)


if __name__ == "__main__":
    main()
