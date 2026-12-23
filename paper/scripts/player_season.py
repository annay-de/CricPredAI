"""Season totals per player (runs for batters, wickets for bowlers) on 2024-2026:
the simulator against a history baseline that knows the same matches played.

Baseline: the player's per-match rate over the three previous IPL seasons
(weights 1, 1/2, 1/4), shrunk toward the role average with 5 pseudo-matches,
times the matches he actually played. The simulator also plays the real XIs,
so both know how many matches each player played.

    python paper/scripts/player_season.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import B, RESULTS, ROOT, SEED, save  # noqa: E402
from data_pipeline import prepare_deliveries  # noqa: E402

FILES = {
    2024: RESULTS / "inputs" / "holdout_2024_players.csv",
    2025: RESULTS / "inputs" / "holdout_2025_players.csv",
    2026: RESULTS / "inputs" / "holdout_2026_players.csv",
}


def season_rates(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.assign(season=frame["date"].dt.year)
    bat = frame.groupby(["season", "batter"]).agg(runs=("runs_batter", "sum")).reset_index().rename(columns={"batter": "player"})
    wk = frame[frame["_bowler_wicket"] == 1].groupby(["season", "bowler"]).size().rename("wickets").reset_index().rename(columns={"bowler": "player"})
    apps = pd.concat([frame[["season", "match_id", c]].rename(columns={c: "player"}) for c in ("batter", "non_striker", "bowler")]).drop_duplicates()
    m = apps.groupby(["season", "player"]).size().rename("matches").reset_index()
    return m.merge(bat, how="left").merge(wk, how="left").fillna(0)


def main() -> None:
    frame = prepare_deliveries(pd.read_csv(ROOT / "Data" / "ipl_cricsheet.csv", low_memory=False))
    rates = season_rates(frame)
    out, rows = {}, []
    for season, path in FILES.items():
        players = pd.read_csv(path)
        hist = rates[(rates["season"] < season) & (rates["season"] >= season - 3)].copy()
        hist["w"] = np.power(0.5, season - 1 - hist["season"])
        for kind, col in (("bat", "runs"), ("bowl", "wickets")):
            g = hist.assign(wx=hist[col] * hist["w"], wm=hist["matches"] * hist["w"]).groupby("player")[["wx", "wm"]].sum()
            prior = g["wx"].sum() / g["wm"].sum()
            rate = (g["wx"] + 5 * prior) / (g["wm"] + 5)
            sub = players[players["kind"] == kind].copy()
            sub["baseline"] = sub["player"].map(rate).fillna(prior) * sub["matches"]
            sub["season"] = season
            rows.append(sub)
    t = pd.concat(rows, ignore_index=True)
    t.to_csv(RESULTS / "player_season.csv", index=False)
    rng = np.random.default_rng(SEED)
    for kind, label in (("bat", "runs"), ("bowl", "wickets")):
        sub = t[t["kind"] == kind]
        res = {"players": int(len(sub)),
               "pearson_sim": float(stats.pearsonr(sub["predicted"], sub["actual"])[0]),
               "pearson_base": float(stats.pearsonr(sub["baseline"], sub["actual"])[0]),
               "spearman_sim": float(stats.spearmanr(sub["predicted"], sub["actual"])[0]),
               "spearman_base": float(stats.spearmanr(sub["baseline"], sub["actual"])[0]),
               "mae_sim": float((sub["predicted"] - sub["actual"]).abs().mean()),
               "mae_base": float((sub["baseline"] - sub["actual"]).abs().mean()),
               "bias_sim": float((sub["predicted"] - sub["actual"]).mean()),
               "bias_base": float((sub["baseline"] - sub["actual"]).mean())}
        # per-match rates remove the matches-played effect that drives raw correlations
        rs, rb, ra = sub["predicted"] / sub["matches"], sub["baseline"] / sub["matches"], sub["actual"] / sub["matches"]
        res["pearson_per_match_sim"] = float(stats.pearsonr(rs, ra)[0])
        res["pearson_per_match_base"] = float(stats.pearsonr(rb, ra)[0])
        diff = (sub["predicted"] - sub["actual"]).abs().to_numpy() - (sub["baseline"] - sub["actual"]).abs().to_numpy()
        idx = rng.integers(0, len(diff), size=(B, len(diff)))
        res["mae_diff_sim_minus_base"] = {"mean": float(diff.mean()), "lo": float(np.percentile(diff[idx].mean(1), 2.5)),
                                          "hi": float(np.percentile(diff[idx].mean(1), 97.5))}
        a, s_, b_ = (x.to_numpy() for x in (ra, rs, rb))
        boot = []
        for i in idx[:2000]:
            boot.append(np.corrcoef(s_[i], a[i])[0, 1] - np.corrcoef(b_[i], a[i])[0, 1])
        res["per_match_corr_diff_sim_minus_base"] = {"mean": float(res["pearson_per_match_sim"] - res["pearson_per_match_base"]),
                                                     "lo": float(np.percentile(boot, 2.5)), "hi": float(np.percentile(boot, 97.5))}
        out[label] = res
    save("player_season.json", out)
    print(out)


if __name__ == "__main__":
    main()
