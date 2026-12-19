"""Rebuild everything the simulator adds around the outcome model, for an
artifacts folder whose models were trained with --cutoff (or on all data).

Uses only data before the cutoff: fitted outcome elasticities, the learned
bowling-change model (with captains), Legends peaks, and venue effects (recent
and all-era). train_models.py builds the same pieces during training; this
refreshes them without retraining the outcome models.

    python refresh_metadata.py --artifacts work/tune_wf --cutoff 2025-01-01
    python refresh_metadata.py --artifacts artifacts --profiles modern lifetime
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

import legends
from bowling_model import build_production
from data_pipeline import prepare_deliveries, season_outcome_tables
from elasticity import fit_all
from venue_effects import attach_venue_effects

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--cutoff", default=None)
    parser.add_argument("--profiles", nargs="+", default=["modern"])
    parser.add_argument("--data", type=Path, default=ROOT / "Data" / "ipl_cricsheet.csv")
    args = parser.parse_args()
    raw = pd.read_csv(args.data, low_memory=False)
    if args.cutoff:
        raw = raw[pd.to_datetime(raw["date"]) < pd.Timestamp(args.cutoff)]
    frame = prepare_deliveries(raw)
    captains = pd.read_csv(ROOT / "Data" / "match_captains.csv", dtype=str).fillna("")
    bowling = build_production(raw, captains)
    peaks = legends.build(frame)
    for profile in args.profiles:
        paths = [args.artifacts / "profiles" / profile / "metadata.json"]
        if profile == "modern" and (args.artifacts / "metadata.json").exists():
            paths.append(args.artifacts / "metadata.json")
        for path in paths:
            meta = json.loads(path.read_text(encoding="utf-8"))
            if not meta.get("season_freq"):
                meta["season_freq"], meta["reference_freq"] = season_outcome_tables(frame)
            meta["outcome_elasticity"] = fit_all(frame, meta["season_freq"], meta["season_environment"])
            meta["bowling_choice"] = bowling
            meta["legends"] = peaks
            for key in ("matchup_adjustment_strength", "batting_position_adjustment_strength", "simulation_calibration"):
                meta.pop(key, None)
            path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        attach_venue_effects(args.artifacts, profile, frame)
        print(profile, "refreshed:", [str(p) for p in paths], flush=True)


if __name__ == "__main__":
    main()
