"""Shared inference helpers: match-clustered bootstrap and Diebold-Mariano tests."""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "paper" / "results"
FIGURES = ROOT / "paper" / "figures"
# Cricsheet's IPL archive: https://cricsheet.org/downloads/ipl_json.zip
ZIP = Path(os.environ.get("CRICSHEET_ZIP", ROOT / "Data" / "ipl_json.zip"))
B = 10_000
SEED = 20261223


def cluster_bootstrap(values: pd.DataFrame, cluster: np.ndarray, columns: list[str], b: int = B, seed: int = SEED) -> dict:
    """Resample whole clusters (matches). Returns mean and 95% percentile CI per column."""
    rng = np.random.default_rng(seed)
    groups = pd.DataFrame(values[columns].to_numpy(), columns=columns).groupby(cluster)
    sums, counts = groups.sum().to_numpy(), groups.size().to_numpy()
    k = len(counts)
    draws = rng.integers(0, k, size=(b, k))
    weights = np.zeros((b, k))
    np.add.at(weights, (np.repeat(np.arange(b), k), draws.ravel()), 1)
    boot = (weights @ sums) / (weights @ counts)[:, None]
    point = sums.sum(0) / counts.sum()
    out = {}
    for i, col in enumerate(columns):
        out[col] = {"mean": float(point[i]), "lo": float(np.percentile(boot[:, i], 2.5)),
                    "hi": float(np.percentile(boot[:, i], 97.5)), "se": float(boot[:, i].std(ddof=1))}
    return out


def dm_test(loss_a: np.ndarray, loss_b: np.ndarray, cluster: np.ndarray | None = None) -> dict:
    """Diebold-Mariano test of equal expected loss, H0: E[a - b] = 0.

    With clusters, the variance of the mean differential uses cluster sums
    (deliveries within a match are dependent); without, matches are treated
    as independent, which holds for one forecast per match.
    """
    d = np.asarray(loss_a, float) - np.asarray(loss_b, float)
    n = len(d)
    if cluster is None:
        se = d.std(ddof=1) / np.sqrt(n)
        dof = n - 1
    else:
        frame = pd.DataFrame({"d": d - d.mean(), "c": cluster})
        s = frame.groupby("c")["d"].sum().to_numpy()
        g = len(s)
        se = np.sqrt((g / (g - 1)) * np.sum(s ** 2)) / n
        dof = g - 1
    t = d.mean() / se
    return {"mean_diff": float(d.mean()), "se": float(se), "t": float(t),
            "p_two_sided": float(2 * stats.t.sf(abs(t), dof)), "n": int(n),
            "clusters": int(len(np.unique(cluster))) if cluster is not None else int(n)}


def save(name: str, payload) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / name).write_text(json.dumps(payload, indent=2, default=float))
