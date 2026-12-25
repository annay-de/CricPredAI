"""Fit the all-time (lifetime) profile's simulation multipliers for fours,
sixes and wickets across eras.

The lifetime profile had borrowed the modern profile's multipliers, fitted on
2025 alone, and simulated innings came out about 13% short of each era's real
scoring. This replays every match of six seasons spread across the IPL's
history (real XIs and toss, each season's own scoring level) and scales the
three outcomes until simulated first innings match the real ones on average.

    python fit_lifetime_calibration.py --zip <ipl_json.zip>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import evaluate_holdout as ev
import fit_sim_calibration as fsc
import lab_core
from data_pipeline import prepare_deliveries
from simulator import load_artifacts

ROOT = Path(__file__).resolve().parent
SEASONS = [2010, 2013, 2016, 2019, 2022, 2025]


_STATE: dict = {}


def _init(zip_path: str, sims: int) -> None:
    frame = prepare_deliveries(pd.read_csv(ROOT / "Data" / "ipl_cricsheet.csv", low_memory=False))
    meta, _, models = load_artifacts("lifetime")
    _STATE.update(frame=frame, meta=meta, models=models, zip=Path(zip_path), sims=sims)


def _season(job: tuple) -> tuple:
    season, multipliers = job
    meta = dict(_STATE["meta"])
    meta["sim_calibration"] = dict(multipliers)
    frame = _STATE["frame"]
    holdout = frame[frame["date"].dt.year == season]
    rosters = ev.match_rosters(_STATE["zip"], season)
    era = lab_core.era_settings(str(season), meta)
    p, a = fsc.season_means(holdout, rosters, _STATE["models"], meta, era, _STATE["sims"])
    return season, p, a


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--sims", type=int, default=20)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--write", action="store_true", help="store the result in the lifetime profile's metadata")
    args = parser.parse_args()
    from multiprocessing import get_context
    multipliers = {"4": 1.0, "6": 1.0, "W": 1.0}
    history = []
    workers = get_context("spawn").Pool(args.workers, initializer=_init, initargs=(str(args.zip), args.sims))
    for round_index in range(args.rounds):
        pred, real = {k: [] for k in multipliers}, {k: [] for k in multipliers}
        for s, p, a in workers.imap_unordered(_season, [(s, dict(multipliers)) for s in SEASONS]):
            for k in multipliers:
                pred[k].append(p[k]); real[k].append(a[k])
            print(s, {k: (round(p[k], 2), round(a[k], 2)) for k in p}, flush=True)
        p, a = ({k: float(np.mean(v)) for k, v in d.items()} for d in (pred, real))
        history.append({"multipliers": dict(multipliers), "predicted": p, "actual": a})
        print("round", round_index, history[-1], flush=True)
        for k in multipliers:
            multipliers[k] = round(multipliers[k] * a[k] / max(1e-6, p[k]), 4)
    workers.close()
    out = ROOT / "work" / "lifetime_sim_calibration.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"multipliers": multipliers, "history": history}, indent=1))
    print("final", multipliers)
    if args.write:
        path = ROOT / "artifacts" / "profiles" / "lifetime" / "metadata.json"
        stored = json.loads(path.read_text())
        stored["sim_calibration"] = multipliers
        stored["sim_calibration_note"] = f"fitted on first innings of {', '.join(map(str, SEASONS))} by fit_lifetime_calibration.py"
        path.write_text(json.dumps(stored, indent=2))
        print("written to", path)


if __name__ == "__main__":
    main()
