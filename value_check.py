"""Does simulated value rank players the way the next season turned out?

    python value_check.py --root work/holdout_wf --season 2026 --workers 4

Builds auction values (auction/pool.py) with artifacts trained only on data
before `season`, then compares them with what each player actually
contributed in that season, per match:

    batting:  runs - league runs per ball x balls faced - wicket cost x outs
    bowling:  league runs per ball x balls bowled - runs conceded + wicket cost x wickets

(wicket cost = the measured runs a wicket is worth, about 7). The check is
the Spearman rank correlation over players with at least five matches that
season, next to the same correlation for a naive forecast: each player's
contribution in the season before. Writes artifacts/evaluation/value_check.json.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

import auction.models as models_mod
import auction.pool as pool_mod
from simulator import load_artifacts

ROOT = Path(__file__).resolve().parent


def contribution(df: pd.DataFrame, cost: float) -> pd.DataFrame:
    legal = df[df["extra_type"].fillna("") != "wides"]
    rpb = df["runs_total"].sum() / max(1, df["valid_ball"].sum())
    bat = legal.groupby("batter").agg(runs=("runs_batter", "sum"), balls=("runs_batter", "size"))
    outs = df[df["player_out"].notna() & (df["wicket_kind"] != "retired hurt")].groupby("player_out").size()
    bat["outs"] = outs.reindex(bat.index).fillna(0)
    bowl = df.groupby("bowler").agg(balls=("valid_ball", "sum"), conceded=("runs_bowler", "sum"))
    bowl["wickets"] = df[df["wicket_kind"].isin(pool_mod.BOWLER_WICKETS)].groupby("bowler").size().reindex(bowl.index).fillna(0)
    matches = pd.concat([df[["batter", "match_id"]].set_axis(["p", "m"], axis=1),
                         df[["bowler", "match_id"]].set_axis(["p", "m"], axis=1),
                         df[["non_striker", "match_id"]].set_axis(["p", "m"], axis=1)]).drop_duplicates().groupby("p").size()
    out = pd.DataFrame({"matches": matches})
    out["bat"] = (bat["runs"] - rpb * bat["balls"] - cost * bat["outs"]).reindex(out.index).fillna(0)
    out["bowl"] = (rpb * bowl["balls"] - bowl["conceded"] + cost * bowl["wickets"]).reindex(out.index).fillna(0)
    out["per_match"] = (out["bat"] + out["bowl"]) / out["matches"]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT / "work" / "holdout_wf")
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--sims", type=int, default=600)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--min-matches", type=int, default=5)
    args = parser.parse_args()

    root = args.root.resolve()
    # The value build, including its worker processes, loads the cutoff artifacts.
    os.environ["AUCTION_ARTIFACTS_ROOT"] = str(root)

    def cutoff_artifacts(pool: str):
        meta, _report, models = load_artifacts(models_mod.POOLS[pool], root=root)
        return meta, models

    df = pool_mod.load_ipl()
    before = df[df["season"] < args.season]
    original = pool_mod.load_ipl
    pool_mod.load_ipl = lambda: before  # values see only seasons before the test season
    payload = pool_mod.build("next", args.sims, args.workers)
    pool_mod.load_ipl = original

    meta, _ = cutoff_artifacts("next")
    cost = float((meta.get("legends") or {}).get("wicket_cost_runs", 7.0))
    actual = contribution(df[df["season"] == args.season], cost)
    previous = contribution(df[df["season"] == args.season - 1], cost)
    value = pd.Series({p["name"]: p["value"] for p in payload["players"]})
    both = actual[actual["matches"] >= args.min_matches].join(value.rename("value"), how="inner")
    rho, p_value = spearmanr(both["value"], both["per_match"])
    naive = both.join(previous["per_match"].rename("previous"), how="inner")
    rho_naive, _ = spearmanr(naive["previous"], naive["per_match"])
    rho_model_same, _ = spearmanr(naive["value"], naive["per_match"])
    out = {
        "season": args.season,
        "artifacts": str(root.relative_to(ROOT)) if root.is_relative_to(ROOT) else str(root),
        "players": int(len(both)),
        "spearman_value_vs_actual": round(float(rho), 3),
        "p_value": float(p_value),
        "players_with_previous_season": int(len(naive)),
        "spearman_value_same_players": round(float(rho_model_same), 3),
        "spearman_previous_season_vs_actual": round(float(rho_naive), 3),
        "top_by_value": [n for n in value.sort_values(ascending=False).index[:15]],
        "top_actual": [n for n in both.sort_values("per_match", ascending=False).index[:15]],
    }
    path = ROOT / "artifacts" / "evaluation" / "value_check.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
