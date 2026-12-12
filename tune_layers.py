"""Tune the simulator's post-hoc layer strengths on a season the models never saw.

The outcome model is followed by multiplicative layers: player matchup,
batting position, chase calibration, style matchups, head-to-head and the
scoring environment. Each has a strength in [0, 1.5]; 0 switches it off.
Strengths are chosen by coordinate descent on per-ball log loss for one
unseen season (models trained with --cutoff before it), so the choice can
then be checked on a later season without touching it.

    python tune_layers.py --artifacts work/tune_full --season 2025 --out work/strengths_full.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import log_loss

from data_pipeline import OUTCOMES, prepare_deliveries
from engine import FIXED_LAYERS, TUNABLE_LAYERS, Conditions, Context
from probability import outcome_log_loss, empirical_matrix
from simulator import default_era, load_artifacts

ROOT = Path(__file__).resolve().parent
GRID = [0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5]
LAYERS = list(TUNABLE_LAYERS) + list(FIXED_LAYERS)


def reference_rpo(frame: pd.DataFrame, before: pd.Timestamp, half_life: float = 5.0) -> float:
    history = frame[frame["date"] < before]
    age = (history["date"].max() - history["date"]).dt.days.clip(lower=0) / 365.25
    weights = np.clip(np.power(0.5, age / half_life), 0.15, 1.0)
    return float(6.0 * (weights * history["runs_total"]).sum() / (weights * history["valid_ball"]).sum())


def season_frame(data: Path, season: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    frame = prepare_deliveries(pd.read_csv(data, low_memory=False))
    return frame, frame[frame["date"].dt.year == season].copy()


def layer_tensor(ctx: Context, frame: pd.DataFrame) -> np.ndarray:
    tensor = np.zeros((len(frame), len(LAYERS), len(OUTCOMES)))
    cache: dict = {}
    for row_index, row in enumerate(frame.itertuples(index=False)):
        venue = str(getattr(row, "venue", ctx.venue))
        key = (row.batter, row.bowler, int(row.bat_pos), int(row.innings), venue)
        logs = cache.get(key)
        if logs is None:
            ctx.venue = venue
            logs = ctx.layer_logs(row.batter, row.bowler, int(row.bat_pos), int(row.innings))
            cache[key] = logs
        for layer_index, layer in enumerate(LAYERS):
            tensor[row_index, layer_index] = logs[layer]
    return tensor


def score(base: np.ndarray, tensor: np.ndarray, strengths: dict, truth) -> float:
    weights = np.array([strengths[layer] for layer in LAYERS])
    adjusted = base * np.exp(np.einsum("nlk,l->nk", tensor, weights))
    adjusted /= adjusted.sum(axis=1, keepdims=True)
    return float(outcome_log_loss(truth, adjusted))


def defaults() -> dict:
    values = {layer: 1.0 for layer in LAYERS}
    values["environment"] = 0.0
    values["venue"] = 0.0
    return values


def tune(base, tensor, truth) -> tuple[dict, float]:
    strengths = defaults()
    best = score(base, tensor, strengths, truth)
    for _ in range(3):
        improved = False
        for layer in TUNABLE_LAYERS:
            for value in GRID:
                trial = dict(strengths, **{layer: value})
                result = score(base, tensor, trial, truth)
                if result < best - 1e-6:
                    best, strengths, improved = result, trial, True
        if not improved:
            break
    return strengths, best


def fit_class_bias(base, tensor, strengths: dict, truth, iterations: int = 30) -> dict:
    """Per-outcome multipliers that make mean predicted frequencies match the
    observed ones on the tuning season (vector bias calibration)."""
    weights = np.array([strengths[layer] for layer in LAYERS])
    adjusted = base * np.exp(np.einsum("nlk,l->nk", tensor, weights))
    adjusted /= adjusted.sum(axis=1, keepdims=True)
    observed = truth.value_counts(normalize=True).reindex(OUTCOMES).fillna(0).to_numpy() + 1e-6
    bias = np.ones(len(OUTCOMES))
    for _ in range(iterations):
        q = adjusted * bias
        q /= q.sum(axis=1, keepdims=True)
        bias *= observed / q.mean(axis=0)
        bias /= bias[OUTCOMES.index("0")]
    return {o: round(float(b), 5) for o, b in zip(OUTCOMES, bias)}


def apply_bias_score(base, tensor, strengths, bias: dict, truth) -> float:
    vector = np.array([bias.get(o, 1.0) for o in OUTCOMES])
    return score(base * vector, tensor, strengths, truth)


PROFILE = "modern"


def prepare(artifacts: Path, frame: pd.DataFrame, holdout: pd.DataFrame, season: int, model: str, overrides: dict | None = None):
    meta, _, models = load_artifacts(PROFILE, root=artifacts)
    meta.update(overrides or {})
    if not meta.get("season_freq"):
        from data_pipeline import season_outcome_tables
        history = frame[frame["date"] < pd.Timestamp(f"{season}-01-01")]
        age = (history["date"].max() - history["date"]).dt.days.clip(lower=0) / 365.25
        weights = np.clip(np.power(0.5, age / 5.0), 0.15, 1.0)
        meta["season_freq"], meta["reference_freq"] = season_outcome_tables(history, weights)
    if not meta.get("reference_rpo"):
        meta["reference_rpo"] = reference_rpo(frame, pd.Timestamp(f"{season}-01-01"))
    era = default_era(meta, season)
    conditions = Conditions(impact_era=era["impact_era"], env_rpo=era["env_rpo"])
    ctx = Context(models, meta, model, conditions)
    empirical = empirical_matrix(models.get("baseline_prior", {}), holdout)
    base = ctx.model_probabilities(holdout, empirical)
    return meta, ctx, base, era


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=ROOT / "Data" / "ipl_cricsheet.csv")
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--model", default="calibrated_blend")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile", default="modern")
    parser.add_argument("--venue-effects", type=Path, default=None, help="JSON from venue_effects.py")
    args = parser.parse_args()
    global PROFILE
    PROFILE = args.profile

    frame, holdout = season_frame(args.data, args.season)
    overrides = {}
    if args.venue_effects:
        overrides["venue_effects"] = json.loads(args.venue_effects.read_text())["effects"]
    meta, ctx, base, era = prepare(args.artifacts, frame, holdout, args.season, args.model, overrides)
    tensor = layer_tensor(ctx, holdout)
    truth = holdout["outcome"]
    off = score(base, tensor, {layer: 0.0 if layer in TUNABLE_LAYERS else 1.0 for layer in LAYERS}, truth)
    on = score(base, tensor, defaults(), truth)
    strengths, tuned = tune(base, tensor, truth)
    bias = fit_class_bias(base, tensor, strengths, truth)
    with_bias = apply_bias_score(base, tensor, strengths, bias, truth)
    if with_bias >= tuned:
        bias = {}
    single = {}
    for layer in TUNABLE_LAYERS:
        alone = {name: 0.0 if name in TUNABLE_LAYERS else 1.0 for name in LAYERS}
        alone[layer] = 1.0
        single[layer] = score(base, tensor, alone, truth)
    payload = {
        "season": args.season,
        "artifacts": str(args.artifacts),
        "model": args.model,
        "era": era,
        "reference_rpo": meta["reference_rpo"],
        "deliveries": int(len(holdout)),
        "log_loss_layers_off": off,
        "log_loss_layers_default": on,
        "log_loss_tuned": tuned,
        "log_loss_single_layer": single,
        "strengths": {k: v for k, v in strengths.items() if k in TUNABLE_LAYERS},
        "class_bias": bias,
        "log_loss_tuned_with_bias": with_bias,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(json.dumps(payload, indent=1))


if __name__ == "__main__":
    main()
