"""Does the simulator spread six chances widely enough between balls?

On a season the models never saw, compare predicted and actual six rates
across bins of the predicted six probability (after all layers). A slope
above 1 on the log scale means big-hitting situations produce sixes even
more often than predicted, and quiet ones less: the chances should be spread
wider. Fits p6' = p6 * (p6 / p6_mean) ** b on one season and checks another.

    python six_spread.py --fit work/tune_wf:2025 --check work/holdout_wf:2026 --strengths work/s_final.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from data_pipeline import OUTCOMES
from tune_layers import LAYERS, defaults, layer_tensor, prepare, season_frame
from probability import outcome_log_loss

SIX = OUTCOMES.index("6")


def adjusted(artifacts: str, season: int, strengths: dict, bias: dict):
    frame, hold = season_frame(Path("Data/ipl_cricsheet.csv"), season)
    meta, ctx, base, _ = prepare(Path(artifacts), frame, hold, season, "xgboost")
    tensor = layer_tensor(ctx, hold)
    weights = np.array([{**defaults(), **strengths}[l] for l in LAYERS])
    vector = np.array([bias.get(o, 1.0) for o in OUTCOMES])
    q = base * vector * np.exp(np.einsum("nlk,l->nk", tensor, weights))
    q /= q.sum(axis=1, keepdims=True)
    return q, hold["outcome"].astype(str).to_numpy()


def spread(q: np.ndarray, b: float, mean6: float) -> np.ndarray:
    q = q.copy()
    q[:, SIX] *= (q[:, SIX] / mean6) ** b
    return q / q.sum(axis=1, keepdims=True)


def report(q, truth, label):
    p6 = q[:, SIX]; y = truth == "6"
    edges = np.quantile(p6, np.linspace(0, 1, 11))
    bins = np.clip(np.searchsorted(edges, p6, side="right") - 1, 0, 9)
    rows = [(float(p6[bins == k].mean()), float(y[bins == k].mean())) for k in range(10)]
    slope = np.polyfit(np.log([r[0] for r in rows]), np.log([max(r[1], 1e-4) for r in rows]), 1)[0]
    print(label, "slope", round(float(slope), 3), "| deciles (pred, actual):", [(round(a, 3), round(b, 3)) for a, b in rows], flush=True)
    return float(slope)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fit", default="work/tune_wf:2025")
    parser.add_argument("--check", default="work/holdout_wf:2026")
    parser.add_argument("--strengths", type=Path, default=Path("work/s_final.json"))
    parser.add_argument("--out", type=Path, default=Path("work/six_spread.json"))
    args = parser.parse_args()
    s = json.loads(args.strengths.read_text())
    art, season = args.fit.split(":")
    q, truth = adjusted(art, int(season), s["strengths"], s.get("class_bias", {}))
    mean6 = float(q[:, SIX].mean())
    report(q, truth, f"fit {season} before")
    grid = np.round(np.arange(-0.3, 0.81, 0.05), 2)
    losses = {float(b): float(outcome_log_loss(truth, spread(q, b, mean6))) for b in grid}
    best = min(losses, key=losses.get)
    print("fit season log loss by b:", {k: round(v, 5) for k, v in losses.items()}, "best", best, flush=True)
    art2, season2 = args.check.split(":")
    q2, truth2 = adjusted(art2, int(season2), s["strengths"], s.get("class_bias", {}))
    report(q2, truth2, f"check {season2} before")
    before, after = outcome_log_loss(truth2, q2), outcome_log_loss(truth2, spread(q2, best, mean6))
    report(spread(q2, best, mean6), truth2, f"check {season2} after")
    print(f"check {season2} log loss: before {before:.5f} after {after:.5f}")
    args.out.write_text(json.dumps({"b": best, "mean6": mean6, "fit_losses": losses, "check_before": before, "check_after": after}, indent=1))


if __name__ == "__main__":
    main()
