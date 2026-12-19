"""Venue layer: how each ground plays beyond what the outcome model expects.

The outcome model has venue as an input, but it is one of many features and
the model shrinks it heavily. This layer measures, per ground, the gap between
observed outcomes and the model's own predictions over recent seasons, so the
players involved are already accounted for (a home side's strength is not
mistaken for the ground). Each gap is shrunk towards zero by a prior worth
``prior_balls`` deliveries, and the overall gap is subtracted so that global
miscalibration does not leak into every ground.

    python venue_effects.py --artifacts work/tune_wf --cutoff 2025-01-01 --out work/venue_2025.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from data_pipeline import OUTCOMES, prepare_deliveries

ROOT = Path(__file__).resolve().parent
SEASONS = 4
HALF_LIFE_YEARS = 2.0
PRIOR_BALLS = 1500.0
MIN_BALLS = 600


def fit_venue_effects(
    base: np.ndarray,
    frame: pd.DataFrame,
    reference_date: pd.Timestamp,
    half_life: float = HALF_LIFE_YEARS,
    prior_balls: float = PRIOR_BALLS,
    min_balls: int = MIN_BALLS,
) -> dict:
    """Shrunk log ratio of observed to predicted outcome rates per venue.

    ``base`` holds the model's outcome probabilities for each row of ``frame``
    (columns in OUTCOMES order)."""
    truth = frame["outcome"].astype(str).to_numpy()
    observed = np.zeros_like(base)
    for k, outcome in enumerate(OUTCOMES):
        observed[:, k] = truth == outcome
    age = (reference_date - frame["date"]).dt.days.clip(lower=0).to_numpy() / 365.25
    weight = np.power(0.5, age / half_life)
    venues = frame["venue"].astype(str).to_numpy()

    total_obs = (weight[:, None] * observed).sum(axis=0) + 1e-9
    total_exp = (weight[:, None] * base).sum(axis=0) + 1e-9
    overall = np.log(total_obs / total_exp)

    effects, balls = {}, {}
    for venue in np.unique(venues):
        if venue == "Unknown":
            continue
        mask = venues == venue
        if mask.sum() < min_balls:
            continue
        w = weight[mask]
        obs = (w[:, None] * observed[mask]).sum(axis=0)
        exp = (w[:, None] * base[mask]).sum(axis=0)
        # Prior: prior_balls deliveries that behaved exactly as predicted.
        pseudo = prior_balls * exp / max(w.sum(), 1e-9)
        ratio = np.log((obs + pseudo) / (exp + pseudo)) - overall
        effects[venue] = {o: round(float(r), 5) for o, r in zip(OUTCOMES, ratio)}
        balls[venue] = int(mask.sum())
    return {
        "effects": effects,
        "balls": balls,
        "seasons": SEASONS,
        "half_life_years": half_life,
        "prior_balls": prior_balls,
        "reference_date": str(reference_date.date()),
    }


def recent_ipl(frame: pd.DataFrame, cutoff: pd.Timestamp, seasons: int | None = SEASONS) -> pd.DataFrame:
    history = frame[frame["date"] < cutoff]
    if "league" in history.columns:
        history = history[history["league"].astype(str).str.upper().isin(["IPL", "", "NAN"])]
    if seasons is None:
        return history.copy()
    first_year = cutoff.year - seasons
    return history[history["date"].dt.year >= first_year].copy()


def venue_effects_for(artifacts: Path, frame: pd.DataFrame, cutoff: pd.Timestamp, model: str = "xgboost",
                      profile: str = "modern", all_eras: bool = False) -> dict:
    from engine import Conditions, Context
    from probability import empirical_matrix
    from simulator import default_era, load_artifacts

    meta, _, models = load_artifacts(profile, root=artifacts)
    recent = recent_ipl(frame, cutoff, None if all_eras else SEASONS)
    era = default_era(meta, cutoff.year - 1)
    ctx = Context(models, meta, model, Conditions(impact_era=era["impact_era"], env_rpo=era["env_rpo"]))
    empirical = empirical_matrix(models.get("baseline_prior", {}), recent)
    base = ctx.model_probabilities(recent, empirical)
    if all_eras:
        # every era counts equally: how the ground has played over its history
        return fit_venue_effects(base, recent, cutoff, half_life=1e9)
    return fit_venue_effects(base, recent, cutoff)


def attach_venue_effects(artifact_dir: Path, profile: str, frame: pd.DataFrame, model: str = "xgboost") -> dict:
    """Fit venue effects for a freshly trained profile and store them in its metadata."""
    cutoff = frame["date"].max() + pd.Timedelta(days=1)
    payload = venue_effects_for(artifact_dir, frame, cutoff, model, profile)
    all_eras = venue_effects_for(artifact_dir, frame, cutoff, model, profile, all_eras=True)
    targets = [artifact_dir / "profiles" / profile / "metadata.json"]
    if profile == "modern" and (artifact_dir / "metadata.json").exists():
        targets.append(artifact_dir / "metadata.json")
    for path in targets:
        meta = json.loads(path.read_text(encoding="utf-8"))
        meta["venue_effects"] = payload["effects"]
        meta["venue_effects_info"] = {k: v for k, v in payload.items() if k != "effects"}
        meta["venue_effects_all"] = all_eras["effects"]
        path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=ROOT / "Data" / "ipl_cricsheet.csv")
    parser.add_argument("--cutoff", required=True, help="First date not used, e.g. 2025-01-01")
    parser.add_argument("--model", default="xgboost")
    parser.add_argument("--profile", default="modern")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--attach", action="store_true", help="Also write the effects into the profile's metadata.")
    args = parser.parse_args()
    frame = prepare_deliveries(pd.read_csv(args.data, low_memory=False))
    if args.attach:
        payload = attach_venue_effects(args.artifacts, args.profile, frame[frame["date"] < pd.Timestamp(args.cutoff)], args.model)
    else:
        payload = venue_effects_for(args.artifacts, frame, pd.Timestamp(args.cutoff), args.model, args.profile)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    for venue, eff in sorted(payload["effects"].items(), key=lambda kv: kv[1]["6"]):
        print(f"{venue:40s} n={payload['balls'][venue]:6d}  4:{eff['4']:+.3f} 6:{eff['6']:+.3f} W:{eff['W']:+.3f} 0:{eff['0']:+.3f}")


if __name__ == "__main__":
    main()
