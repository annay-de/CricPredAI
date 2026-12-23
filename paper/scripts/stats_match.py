"""Match-level results on 2024-2026: pre-match win probabilities and first-innings
total distributions, against Elo and climatological benchmarks.

    python paper/scripts/stats_match.py
"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import optimize, stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import B, FIGURES, RESULTS, ROOT, SEED, ZIP, dm_test, save  # noqa: E402

ALIASES = {
    "Delhi Daredevils": "Delhi Capitals", "Kings XI Punjab": "Punjab Kings",
    "Royal Challengers Bangalore": "Royal Challengers Bengaluru", "Rising Pune Supergiants": "Rising Pune Supergiant",
}
SEASON_FILES = {
    2024: RESULTS / "inputs" / "holdout_2024_matches.csv",
    2025: RESULTS / "inputs" / "holdout_2025_matches.csv",
    2026: RESULTS / "inputs" / "holdout_2026_matches.csv",
}


# ---------------------------------------------------------------- data

def all_matches() -> pd.DataFrame:
    rows = []
    with zipfile.ZipFile(ZIP) as z:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
            d = json.loads(z.read(name))
            info, inns = d["info"], d.get("innings", [])
            if not inns:
                continue
            first = inns[0]["team"]
            teams = [ALIASES.get(t, t) for t in info["teams"]]
            first = ALIASES.get(first, first)
            second = teams[1] if teams[0] == first else teams[0]
            runs = sum(dl["runs"]["total"] for ov in inns[0].get("overs", []) for dl in ov["deliveries"])
            winner = (info.get("outcome") or {}).get("winner")
            winner = ALIASES.get(winner, winner) if winner else None
            rows.append({"match_id": f"ipl_{Path(name).stem}", "date": pd.Timestamp(info["dates"][0]), "first": first, "second": second,
                         "winner": winner, "first_runs": runs, "venue": info.get("venue", ""),
                         "overs_limit": info.get("overs", 20), "rain": "method" in (info.get("outcome") or {})})
    m = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    m["season"] = m["date"].dt.year
    m["first_won"] = np.where(m["winner"].isna(), np.nan, (m["winner"] == m["first"]).astype(float))
    return m


# ---------------------------------------------------------------- Elo

def elo_run(m: pd.DataFrame, k: float, home: float, carry: float, update_in: set[int] | None = None) -> np.ndarray:
    """Pre-match P(batting-first side wins). Ratings regress toward 1500 by
    `carry` between seasons. Seasons in `update_in` are scored with ratings
    frozen at the season start when update_in is given and excludes them."""
    rating: dict[str, float] = {}
    out = np.full(len(m), np.nan)
    season = None
    frozen: dict[str, float] | None = None
    for i, r in enumerate(m.itertuples(index=False)):
        if r.season != season:
            season = r.season
            rating = {t: 1500 + carry * (v - 1500) for t, v in rating.items()}
            frozen = dict(rating)
        use = frozen if (update_in is not None and r.season in update_in) else rating
        ra, rb = use.get(r.first, 1500.0), use.get(r.second, 1500.0)
        p = 1 / (1 + 10 ** (-(ra - rb + home) / 400))
        out[i] = p
        if not np.isnan(r.first_won):
            a, b = rating.get(r.first, 1500.0), rating.get(r.second, 1500.0)
            e = 1 / (1 + 10 ** (-(a - b + home) / 400))
            rating[r.first] = a + k * (r.first_won - e)
            rating[r.second] = b - k * (r.first_won - e)
    return out


def fit_elo(m: pd.DataFrame) -> dict:
    train = (m["season"] >= 2012) & (m["season"] <= 2023) & m["first_won"].notna()

    def loss(x):
        k, home, carry = x
        p = np.clip(elo_run(m, k, home, carry), 1e-6, 1 - 1e-6)[train]
        y = m.loc[train, "first_won"].to_numpy()
        return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))

    best = None
    for k in (4, 8, 12, 16, 24, 32):
        for carry in (0.5, 0.75, 1.0):
            for home in (-30, -10, 0, 10):
                v = loss((k, home, carry))
                if best is None or v < best[0]:
                    best = (v, k, home, carry)
    res = optimize.minimize(loss, best[1:], method="Nelder-Mead", options={"xatol": 0.5, "fatol": 1e-6, "maxiter": 200})
    k, home, carry = res.x
    return {"k": float(k), "bat_first_offset": float(home), "season_carry": float(np.clip(carry, 0, 1)), "train_log_loss": float(res.fun),
            "train_matches": int(train.sum())}


# ---------------------------------------------------------------- scoring

def scores(p: np.ndarray, y: np.ndarray) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return {"brier": float(np.mean((p - y) ** 2)), "log_loss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
            "accuracy": float(np.mean((p > 0.5) == (y == 1))) if np.all(p != 0.5) else float("nan")}


def boot_scores(forecasts: dict, y: np.ndarray, b: int = B) -> dict:
    rng = np.random.default_rng(SEED)
    n = len(y)
    idx = rng.integers(0, n, size=(b, n))
    out = {}
    for name, p in forecasts.items():
        p = np.clip(p, 1e-6, 1 - 1e-6)
        br = (p - y) ** 2
        ll = -(y * np.log(p) + (1 - y) * np.log(1 - p))
        acc = ((p > 0.5) == (y == 1)).astype(float) if np.all(p != 0.5) else np.full(n, np.nan)
        res = {}
        for label, v in (("brier", br), ("log_loss", ll), ("accuracy", acc)):
            draws = v[idx].mean(axis=1)
            res[label] = {"mean": float(v.mean()), "lo": float(np.nanpercentile(draws, 2.5)), "hi": float(np.nanpercentile(draws, 97.5))}
        out[name] = res
    return out


def murphy(p: np.ndarray, y: np.ndarray, bins: int = 5) -> dict:
    """Brier = reliability - resolution + uncertainty, with equal-count bins."""
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    idx = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, bins - 1)
    ybar = y.mean()
    rel = res = 0.0
    table = []
    for b in range(bins):
        m = idx == b
        if not m.any():
            continue
        pk, ok, nk = p[m].mean(), y[m].mean(), m.sum()
        rel += nk * (pk - ok) ** 2
        res += nk * (ok - ybar) ** 2
        table.append({"bin": b, "mean_pred": float(pk), "observed": float(ok), "n": int(nk),
                      "lo": float(stats.beta.ppf(0.025, ok * nk + 0.5, (1 - ok) * nk + 0.5)),
                      "hi": float(stats.beta.ppf(0.975, ok * nk + 0.5, (1 - ok) * nk + 0.5))})
    n = len(y)
    return {"reliability": rel / n, "resolution": res / n, "uncertainty": float(ybar * (1 - ybar)), "bins": table}


def recalibration(p: np.ndarray, y: np.ndarray) -> dict:
    import statsmodels.api as sm
    x = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6)))
    fit = sm.Logit(y, sm.add_constant(x)).fit(disp=0)
    ci = fit.conf_int()
    return {"intercept": float(fit.params[0]), "intercept_ci": [float(ci[0][0]), float(ci[0][1])],
            "slope": float(fit.params[1]), "slope_ci": [float(ci[1][0]), float(ci[1][1])],
            "slope_p_vs_0": float(fit.pvalues[1])}


def crps_sample(samples: np.ndarray, x: float) -> float:
    s = np.sort(samples)
    n = len(s)
    return float(np.mean(np.abs(s - x)) - np.sum((2 * np.arange(1, n + 1) - n - 1) * s) / (n * n))


def crps_normal(mu: float, sd: float, x: float) -> float:
    z = (x - mu) / sd
    return float(sd * (z * (2 * stats.norm.cdf(z) - 1) + 2 * stats.norm.pdf(z) - 1 / np.sqrt(np.pi)))


# ---------------------------------------------------------------- main

def main() -> None:
    m = all_matches()
    full_innings = m[(m["overs_limit"] == 20) & ~m["rain"]]
    sims = pd.concat([pd.read_csv(f).assign(season=s) for s, f in SEASON_FILES.items()], ignore_index=True)
    sims = sims.merge(m[["match_id", "first_won", "first", "second"]].rename(columns={"first_won": "fw", "first": "f2", "second": "s2"}), on="match_id", how="left")
    out = {"matches": {"simulated": int(len(sims))}}

    # ---- win probability
    elo = fit_elo(m)
    out["elo_fit"] = elo
    m["elo_live"] = elo_run(m, elo["k"], elo["bat_first_offset"], elo["season_carry"])
    m["elo_frozen"] = elo_run(m, elo["k"], elo["bat_first_offset"], elo["season_carry"], update_in={2024, 2025, 2026})
    d = sims.merge(m[["match_id", "elo_live", "elo_frozen", "date"]], on="match_id", how="left").dropna(subset=["fw", "p_first"])
    hist_rate = {s: float(m[(m["season"] < s) & (m["season"] >= s - 3)]["first_won"].mean()) for s in SEASON_FILES}
    d["bat_first_rate"] = d["season"].map(hist_rate)
    d["coin"] = 0.5
    d["combo"] = 0.5 * d["p_first"] + 0.5 * d["elo_frozen"]
    y = d["fw"].to_numpy()
    forecasts = {"simulator": d["p_first"].to_numpy(), "coin_flip": d["coin"].to_numpy(), "bat_first_rate": d["bat_first_rate"].to_numpy(),
                 "elo_frozen": d["elo_frozen"].to_numpy(), "elo_live": d["elo_live"].to_numpy(), "simulator_elo_average": d["combo"].to_numpy()}
    out["matches"]["settled"] = int(len(d))
    out["win_scores"] = boot_scores(forecasts, y)
    br = {k: (np.clip(v, 1e-6, 1 - 1e-6) - y) ** 2 for k, v in forecasts.items()}
    ll = {k: -(y * np.log(np.clip(v, 1e-6, 1 - 1e-6)) + (1 - y) * np.log(1 - np.clip(v, 1e-6, 1 - 1e-6))) for k, v in forecasts.items()}
    out["win_dm"] = {f"{a}_vs_{b}": {"brier": dm_test(br[a], br[b]), "log_loss": dm_test(ll[a], ll[b])}
                     for a, b in [("simulator", "coin_flip"), ("simulator", "bat_first_rate"), ("simulator", "elo_frozen"), ("simulator", "elo_live"),
                                  ("elo_frozen", "coin_flip"), ("elo_live", "coin_flip"), ("simulator_elo_average", "simulator"), ("simulator_elo_average", "elo_frozen")]}
    out["win_by_season"] = {int(s): {k: scores(g[c].to_numpy(), g["fw"].to_numpy()) for k, c in
                                    [("simulator", "p_first"), ("elo_frozen", "elo_frozen"), ("elo_live", "elo_live")]} | {"n": int(len(g))}
                            for s, g in d.groupby("season")}
    p = d["p_first"].to_numpy()
    fav = (p > 0.5) == (y == 1)
    out["favourite"] = {"won": int(fav.sum()), "n": int(len(fav)), "share": float(fav.mean()),
                        "binom_p_two_sided_vs_half": float(stats.binomtest(int(fav.sum()), len(fav), 0.5).pvalue),
                        "wilson_ci": [float(x) for x in stats.binomtest(int(fav.sum()), len(fav)).proportion_ci(method="wilson")]}
    out["murphy"] = {k: murphy(forecasts[k], y) for k in ("simulator", "elo_frozen")}
    out["recalibration"] = {k: recalibration(forecasts[k], y) for k in ("simulator", "elo_frozen", "elo_live")}
    out["spread"] = {k: {"sd": float(np.std(v)), "min": float(np.min(v)), "max": float(np.max(v)),
                         "share_outside_40_60": float(np.mean((v < 0.4) | (v > 0.6)))} for k, v in forecasts.items() if k != "coin_flip"}
    # if the simulator were the true model: the accuracy and Brier it should get
    rng = np.random.default_rng(SEED)
    fake = rng.random((B, len(p))) < p
    acc_draws = ((p > 0.5) == fake).mean(axis=1)
    brier_draws = ((p - fake) ** 2).mean(axis=1)
    out["self_consistency"] = {"expected_accuracy": float(np.mean(np.maximum(p, 1 - p))),
                               "accuracy_95": [float(np.percentile(acc_draws, 2.5)), float(np.percentile(acc_draws, 97.5))],
                               "expected_brier": float(np.mean(p * (1 - p))),
                               "brier_95": [float(np.percentile(brier_draws, 2.5)), float(np.percentile(brier_draws, 97.5))],
                               "observed_accuracy": float(fav.mean()), "observed_brier": float(np.mean((p - y) ** 2))}
    # matches needed to tell a forecaster with accuracy a from a coin, 5% two-sided, 80% power
    out["power"] = {f"{a:.2f}": int(np.ceil(((stats.norm.ppf(0.975) * 0.5 + stats.norm.ppf(0.8) * np.sqrt(a * (1 - a))) / (a - 0.5)) ** 2))
                    for a in (0.52, 0.54, 0.55, 0.56, 0.58, 0.60)}

    # ---- first-innings totals
    t = sims.dropna(subset=["actual_first"]).copy()
    crps_rows = []
    for r in t.itertuples(index=False):
        s = r.season
        prev = full_innings[full_innings["season"] == s - 1]["first_runs"].to_numpy()
        prev3 = full_innings[(full_innings["season"] >= s - 3) & (full_innings["season"] < s)]
        w3 = np.power(0.5, (s - 1 - prev3["season"]).to_numpy())
        so_far = full_innings[(full_innings["season"] == s) & (full_innings["date"] < pd.Timestamp(r.date))]["first_runs"].to_numpy()
        shift = (so_far.mean() - prev.mean()) if len(so_far) >= 5 else 0.0
        venue_prev = full_innings[(full_innings["season"] < s) & (full_innings["season"] >= s - 3) & (full_innings["venue"].str.split(",").str[0] == str(r.venue).split(",")[0])]["first_runs"]
        mu_venue = venue_prev.mean() if len(venue_prev) >= 5 else prev.mean()
        x = float(r.actual_first)
        rng3 = np.random.default_rng(SEED)
        draw3 = rng3.choice(prev3["first_runs"].to_numpy(), size=2000, p=w3 / w3.sum())
        crps_rows.append({
            "match_id": r.match_id, "season": s, "actual": x,
            "simulator": float(r.crps),
            "clim_prev_season": crps_sample(prev, x),
            "clim_3_seasons": crps_sample(draw3, x),
            "clim_prev_shifted_in_season": crps_sample(prev + shift, x),
            "normal_venue_mean": crps_normal(mu_venue, prev.std(ddof=1), x),
            "sim_in_80": float(r.pred_p10 <= x <= r.pred_p90), "pit": float(r.pit),
            "sim_mean": float(r.pred_mean), "prev_mean": float(prev.mean()),
        })
    c = pd.DataFrame(crps_rows)
    c.to_csv(RESULTS / "totals_crps.csv", index=False)
    cols = ["simulator", "clim_prev_season", "clim_3_seasons", "clim_prev_shifted_in_season", "normal_venue_mean"]
    rngb = np.random.default_rng(SEED)
    idx = rngb.integers(0, len(c), size=(B, len(c)))
    out["totals"] = {col: {"crps": float(c[col].mean()), "lo": float(np.percentile(c[col].to_numpy()[idx].mean(1), 2.5)),
                           "hi": float(np.percentile(c[col].to_numpy()[idx].mean(1), 97.5))} for col in cols}
    out["totals_dm"] = {f"simulator_vs_{b}": dm_test(c["simulator"], c[b]) for b in cols[1:]}
    out["totals_skill"] = {b: float(1 - c["simulator"].mean() / c[b].mean()) for b in cols[1:]}
    out["totals_by_season"] = {int(s): {col: float(g[col].mean()) for col in cols} | {"n": int(len(g)), "coverage_80": float(g["sim_in_80"].mean())}
                               for s, g in c.groupby("season")}
    cov = c["sim_in_80"]
    out["coverage_80"] = {"share": float(cov.mean()), "n": int(len(cov)),
                          "wilson_ci": [float(x) for x in stats.binomtest(int(cov.sum()), len(cov)).proportion_ci(method="wilson")]}
    pit = c["pit"].to_numpy()
    counts = np.histogram(pit, bins=10, range=(0, 1))[0]
    out["pit"] = {"counts": counts.tolist(), "chi2_p": float(stats.chisquare(counts).pvalue), "ks_p": float(stats.kstest(pit, "uniform").pvalue)}
    out["totals_bias"] = {"mean_error_sim": float((c["sim_mean"] - c["actual"]).mean()), "mae_sim": float((c["sim_mean"] - c["actual"]).abs().mean()),
                          "mae_prev_mean": float((c["prev_mean"] - c["actual"]).abs().mean()),
                          "corr_sim_mean_actual": float(np.corrcoef(c["sim_mean"], c["actual"])[0, 1])}
    save("match_stats.json", out)
    d.to_csv(RESULTS / "win_forecasts.csv", index=False)

    # ---- figures
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.4))
    ax = axes[0]
    for name, colour in (("simulator", "#BD1B1F"), ("elo_frozen", "#2A4C9E")):
        bins = pd.DataFrame(out["murphy"][name]["bins"])
        ax.errorbar(bins["mean_pred"], bins["observed"], yerr=[bins["observed"] - bins["lo"], bins["hi"] - bins["observed"]],
                    fmt="o-", color=colour, ms=4, lw=1.2, capsize=2, label={"simulator": "Simulator", "elo_frozen": "Elo (season start)"}[name])
    ax.plot([0.2, 0.8], [0.2, 0.8], color="0.7", lw=1)
    ax.set_xlim(0.2, 0.8); ax.set_ylim(0.1, 0.9)
    ax.set_xlabel("Predicted P(batting first wins)"); ax.set_ylabel("Observed share"); ax.legend(fontsize=8, frameon=False)
    ax.set_title("Win probability reliability", fontsize=10)
    ax = axes[1]
    ax.bar(np.arange(10) / 10 + 0.05, counts, width=0.09, color="#2A4C9E")
    ax.axhline(len(pit) / 10, color="#BD1B1F", lw=1)
    ax.set_xlabel("PIT of actual first-innings total"); ax.set_ylabel("Matches"); ax.set_title("Total distribution calibration", fontsize=10)
    ax = axes[2]
    ax.scatter(c["sim_mean"], c["actual"], s=8, color="#2A4C9E", alpha=0.7)
    lo, hi = 100, 290
    ax.plot([lo, hi], [lo, hi], color="0.7", lw=1)
    ax.set_xlim(lo, hi); ax.set_ylim(lo, hi)
    ax.set_xlabel("Simulated mean first-innings total"); ax.set_ylabel("Actual"); ax.set_title("Totals", fontsize=10)
    fig.tight_layout()
    fig.savefig(FIGURES / "match_level.pdf")
    print(json.dumps({k: out[k] for k in ("win_scores", "favourite", "self_consistency", "totals", "totals_dm", "coverage_80", "pit")}, indent=1)[:4000])


if __name__ == "__main__":
    main()
