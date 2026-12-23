"""Per-delivery results: log loss by model and layer setting, with match-clustered
bootstrap CIs, Diebold-Mariano tests against the baseline, layer ablations and
calibration of the outcome probabilities.

    python paper/scripts/stats_ball.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import FIGURES, RESULTS, cluster_bootstrap, dm_test, save  # noqa: E402
from data_pipeline import OUTCOMES  # noqa: E402


def main() -> None:
    table = pd.read_parquet(RESULTS / "ball_losses.parquet")
    loss_cols = [c for c in table.columns if ":" in c]
    out = {"deliveries": {}, "by_season": {}, "pooled": {}, "dm_vs_baseline": {}, "dm_layers": {}, "ablation": {}}
    for scope, frame in [("pooled", table)] + [(int(s), g) for s, g in table.groupby("season")]:
        cluster = frame["match_id"].to_numpy()
        boot = cluster_bootstrap(frame, cluster, loss_cols, b=2000)
        key = "pooled" if scope == "pooled" else "by_season"
        target = out[key] if scope == "pooled" else out[key].setdefault(scope, {})
        target.update(boot)
        out["deliveries"][str(scope)] = {"balls": int(len(frame)), "matches": int(frame["match_id"].nunique())}
        dm = {}
        for col in loss_cols:
            if col != "baseline_prior:model":
                dm[col] = dm_test(frame[col], frame["baseline_prior:model"], cluster)
        out["dm_vs_baseline"][str(scope)] = dm
        layer_dm = {}
        for model in ("xgboost", "calibrated_blend", "sgd_logistic"):
            layer_dm[f"{model}:shipped_vs_model"] = dm_test(frame[f"{model}:shipped"], frame[f"{model}:model"], cluster)
            for layer in ("style", "head_to_head", "environment", "venue"):
                layer_dm[f"{model}:drop_{layer}_vs_shipped"] = dm_test(frame[f"{model}:drop_{layer}"], frame[f"{model}:shipped"], cluster)
                layer_dm[f"{model}:only_{layer}_vs_model"] = dm_test(frame[f"{model}:only_{layer}"], frame[f"{model}:model"], cluster)
        out["dm_layers"][str(scope)] = layer_dm
        # model vs model (does gradient boosting beat a linear model?)
        out.setdefault("dm_models", {})[str(scope)] = {
            "xgboost_vs_sgd": dm_test(frame["xgboost:model"], frame["sgd_logistic:model"], cluster),
            "blend_vs_xgboost": dm_test(frame["calibrated_blend:model"], frame["xgboost:model"], cluster),
        }

    # calibration of the main model, pooled over seasons
    probs = np.load(RESULTS / "ball_probs.npz")
    y = table["y"].to_numpy()
    calib, rows = {}, []
    for name in ("baseline_prior:model", "xgboost:model", "xgboost:shipped"):
        p = np.concatenate([probs[f"{s}:{name}"] for s in (2024, 2025, 2026)])
        per_class = {}
        for k, outcome in enumerate(OUTCOMES):
            pk, yk = p[:, k], (y == k).astype(float)
            per_class[outcome] = {"mean_pred": float(pk.mean()), "observed": float(yk.mean())}
            if name == "xgboost:shipped" and outcome in ("0", "1", "4", "6", "W"):
                edges = np.quantile(pk, np.linspace(0, 1, 11))
                idx = np.clip(np.searchsorted(edges, pk, side="right") - 1, 0, 9)
                for b in range(10):
                    m = idx == b
                    if m.sum():
                        rows.append({"outcome": outcome, "bin": b, "pred": float(pk[m].mean()), "obs": float(yk[m].mean()), "n": int(m.sum())})
        brier = float(np.mean(np.sum((p - np.eye(len(OUTCOMES))[y]) ** 2, axis=1)))
        calib[name] = {"per_class": per_class, "multiclass_brier": brier}
    out["calibration"] = calib
    pd.DataFrame(rows).to_csv(RESULTS / "ball_reliability.csv", index=False)
    save("ball_stats.json", out)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rel = pd.DataFrame(rows)
    fig, axes = plt.subplots(1, 5, figsize=(13, 2.9))
    for ax, outcome in zip(axes, ("0", "1", "4", "6", "W")):
        r = rel[rel["outcome"] == outcome]
        hi = max(r["pred"].max(), r["obs"].max()) * 1.08
        ax.plot([0, hi], [0, hi], color="0.7", lw=1)
        ax.plot(r["pred"], r["obs"], "o-", color="#2A4C9E", ms=3.5, lw=1.2)
        ax.set_title({"0": "Dot ball", "1": "Single", "4": "Four", "6": "Six", "W": "Wicket"}[outcome], fontsize=10)
        ax.set_xlim(0, hi); ax.set_ylim(0, hi)
        ax.set_xlabel("Predicted", fontsize=8); ax.tick_params(labelsize=7)
    axes[0].set_ylabel("Observed", fontsize=8)
    fig.tight_layout()
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / "ball_reliability.pdf")
    print("pooled xgboost:shipped", out["pooled"]["xgboost:shipped"], out["dm_vs_baseline"]["pooled"]["xgboost:shipped"])


if __name__ == "__main__":
    main()
