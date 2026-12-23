"""Per-delivery predictions on three held-out IPL seasons, saved for inference.

For each season s in 2024, 2025, 2026 the walk-forward model trained only on
matches before s scores every delivery of s. We keep the per-delivery log loss
of each model and layer setting, plus full probability vectors for the
baseline and the main model, so later scripts can bootstrap by match and run
Diebold-Mariano tests.

    python paper/scripts/ball_level.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import tune_layers  # noqa: E402
from data_pipeline import OUTCOMES  # noqa: E402
from tune_layers import LAYERS, TUNABLE_LAYERS, defaults, layer_tensor, prepare, season_frame  # noqa: E402

OUT = ROOT / "paper" / "results"
SEASONS = {
    2024: (ROOT / "work" / "tune_wf_2024", OUT / "inputs" / "venue_2024.json"),
    2025: (ROOT / "work" / "tune_wf", OUT / "inputs" / "venue_2025.json"),
    2026: (ROOT / "work" / "holdout_wf", OUT / "inputs" / "venue_2026.json"),
}
# Shipped layer strengths: chosen on 2025, so 2025 is not clean for layers.
SHIPPED = {"style": 0.25, "head_to_head": 0.0, "environment": 0.25, "venue": 0.25}
MODELS = ("baseline_prior", "sgd_logistic", "xgboost", "calibrated_blend")


def adjusted(base: np.ndarray, tensor: np.ndarray, strengths: dict) -> np.ndarray:
    weights = np.array([strengths[layer] for layer in LAYERS])
    p = base * np.exp(np.einsum("nlk,l->nk", tensor, weights))
    return p / p.sum(axis=1, keepdims=True)


def main() -> None:
    tune_layers.PROFILE = "modern"
    frame = None
    rows, probs = [], {}
    for season, (artifacts, venue_path) in SEASONS.items():
        if frame is None:
            frame, _ = season_frame(ROOT / "Data" / "ipl_cricsheet.csv", season)
        holdout = frame[frame["date"].dt.year == season].copy()
        truth = holdout["outcome"].map({o: i for i, o in enumerate(OUTCOMES)}).to_numpy()
        overrides = {}
        if venue_path.exists():
            overrides["venue_effects"] = json.loads(venue_path.read_text())["effects"]
        off = {layer: 0.0 if layer in TUNABLE_LAYERS else 1.0 for layer in LAYERS}
        settings = {
            "model": off,
            "shipped": {**defaults(), **SHIPPED},
        }
        for layer in TUNABLE_LAYERS:  # one layer at a time, at its shipped strength
            settings[f"only_{layer}"] = dict(off, **{layer: SHIPPED[layer] or 1.0})
        for layer in TUNABLE_LAYERS:  # drop one layer from the shipped setting
            settings[f"drop_{layer}"] = dict(settings["shipped"], **{layer: 0.0})
        table = pd.DataFrame({
            "season": season,
            "match_id": holdout["match_id"].to_numpy(),
            "innings": holdout["innings"].to_numpy(),
            "over": holdout["over"].to_numpy() if "over" in holdout else -1,
            "y": truth,
        })
        for model in MODELS:
            _, ctx, base, _ = prepare(artifacts, frame, holdout, season, model, overrides)
            tensor = layer_tensor(ctx, holdout)
            for name, strengths in settings.items():
                if model == "baseline_prior" and name != "model":
                    continue
                p = adjusted(base, tensor, strengths)
                ll = -np.log(np.clip(p[np.arange(len(p)), truth], 1e-15, 1))
                table[f"{model}:{name}"] = ll
                if name in ("model", "shipped") and model in ("baseline_prior", "xgboost"):
                    probs[f"{season}:{model}:{name}"] = p.astype(np.float32)
                print(season, model, name, round(float(ll.mean()), 5), flush=True)
        rows.append(table)
    out = pd.concat(rows, ignore_index=True)
    out.to_parquet(OUT / "ball_losses.parquet", index=False)
    np.savez_compressed(OUT / "ball_probs.npz", **probs)
    print("saved", len(out), "deliveries")


if __name__ == "__main__":
    main()
