"""Does simulated value rank players the way the next season turned out?

    python value_check.py --root work/holdout_wf --season 2026 --workers 4

Builds auction values (auction/pool.py) with artifacts trained only on data
before `season`, then compares them with what each player actually
contributed in that season, per match, against an average player in the same
job (so an average batter and an average bowler both score zero):

    batting:  runs - league rate x balls faced - wicket cost x (outs - league out rate x balls faced)
    bowling:  league rate x balls bowled - runs conceded + wicket cost x (wickets - league wicket rate x balls bowled)

(wicket cost = the measured runs a wicket is worth, about 7). The check is
the Spearman rank correlation over players with enough matches that season,
next to two simple forecasts (the previous season, the last three seasons)
and the season's own split-half reliability, which caps what any forecast
can reach. Writes artifacts/evaluation/value_check.json.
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
    """Runs a player is worth per match above an average player in the same
    job: batting against the league's runs and dismissals per ball faced,
    bowling against the league's runs and wickets per ball bowled. An average
    batter and an average bowler both come out at zero."""
    legal = df[df["extra_type"].fillna("") != "wides"]
    balls = max(1, int(df["valid_ball"].sum()))
    rpb = df["runs_total"].sum() / balls
    dismissals = df["player_out"].notna() & (df["wicket_kind"] != "retired hurt")
    out_rate = dismissals.sum() / max(1, len(legal))
    bat_rpb = legal["runs_batter"].sum() / max(1, len(legal))
    bat = legal.groupby("batter").agg(runs=("runs_batter", "sum"), balls=("runs_batter", "size"))
    bat["outs"] = df[dismissals].groupby("player_out").size().reindex(bat.index).fillna(0)
    bowl = df.groupby("bowler").agg(balls=("valid_ball", "sum"), conceded=("runs_bowler", "sum"))
    taken = df["wicket_kind"].isin(pool_mod.BOWLER_WICKETS)
    bowl["wickets"] = df[taken].groupby("bowler").size().reindex(bowl.index).fillna(0)
    bowl_rpb = df["runs_bowler"].sum() / balls
    wkt_rate = taken.sum() / balls
    matches = pd.concat([df[["batter", "match_id"]].set_axis(["p", "m"], axis=1),
                         df[["bowler", "match_id"]].set_axis(["p", "m"], axis=1),
                         df[["non_striker", "match_id"]].set_axis(["p", "m"], axis=1)]).drop_duplicates().groupby("p").size()
    out = pd.DataFrame({"matches": matches})
    bat_value = bat["runs"] - bat_rpb * bat["balls"] - cost * (bat["outs"] - out_rate * bat["balls"])
    bowl_value = bowl_rpb * bowl["balls"] - bowl["conceded"] + cost * (bowl["wickets"] - wkt_rate * bowl["balls"])
    out["bat"] = bat_value.reindex(out.index).fillna(0)
    out["bowl"] = bowl_value.reindex(out.index).fillna(0)
    out["per_match"] = (out["bat"] + out["bowl"]) / out["matches"]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT / "work" / "holdout_wf")
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--sims", type=int, default=600)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--min-matches", type=int, default=5)
    parser.add_argument("--pool-file", type=Path, default=None, help="reuse values saved by an earlier run")
    args = parser.parse_args()

    root = args.root.resolve()
    # The value build, including its worker processes, loads the cutoff artifacts.
    os.environ["AUCTION_ARTIFACTS_ROOT"] = str(root)

    def cutoff_artifacts(pool: str):
        meta, _report, models = load_artifacts(models_mod.POOLS[pool], root=root)
        return meta, models

    df = pool_mod.load_ipl()
    saved = args.pool_file or ROOT / "work" / f"value_check_pool_{args.season}.json"
    if args.pool_file and saved.exists():
        payload = json.loads(saved.read_text(encoding="utf-8"))
    else:
        before = df[df["season"] < args.season]
        original = pool_mod.load_ipl
        pool_mod.load_ipl = lambda: before  # values see only seasons before the test season
        payload = pool_mod.build("next", args.sims, args.workers)
        pool_mod.load_ipl = original
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(payload), encoding="utf-8")

    meta, _ = cutoff_artifacts("next")
    cost = float((meta.get("legends") or {}).get("wicket_cost_runs", 7.0))
    season = df[df["season"] == args.season]
    actual = contribution(season, cost)
    previous = contribution(df[df["season"] == args.season - 1], cost)
    record = contribution(df[(df["season"] < args.season) & (df["season"] >= args.season - 3)], cost)
    value = pd.Series({p["name"]: p["value"] for p in payload["players"]})
    rows = []
    for minimum in (5, 8, 10, 12):
        both = (actual[actual["matches"] >= minimum].join(value.rename("value"), how="inner")
                .join(previous["per_match"].rename("previous")).join(record["per_match"].rename("record")))
        rho = lambda col: round(float(spearmanr(both[col], both["per_match"], nan_policy="omit")[0]), 3)
        rows.append({"min_matches": minimum, "players": int(len(both)), "simulated_value": rho("value"),
                     "previous_season": rho("previous"), "last_three_seasons": rho("record")})
    # How repeatable is a season's contribution at all? Odd against even matches.
    ids = sorted(season["match_id"].unique())
    odd = set(ids[::2])
    first, second = contribution(season[season["match_id"].isin(odd)], cost), contribution(season[~season["match_id"].isin(odd)], cost)
    halves = first[first["matches"] >= 4].join(second[second["matches"] >= 4]["per_match"].rename("other"), how="inner")
    split_half = round(float(spearmanr(halves["per_match"], halves["other"])[0]), 3)
    main_row = rows[0]
    out = {
        "season": args.season,
        "artifacts": str(root.relative_to(ROOT)) if root.is_relative_to(ROOT) else str(root),
        "rank_correlation_with_actual": rows,
        "split_half_reliability": {"players": int(len(halves)), "spearman_odd_vs_even_matches": split_half},
        "verdict": (
            f"A season's contribution barely repeats within itself (odd against even matches: {split_half}), so no "
            f"forecast can rank players closely on one season. Simulated value ({main_row['simulated_value']}) sits in "
            f"the same range as the previous season ({main_row['previous_season']}) and the last three seasons "
            f"({main_row['last_three_seasons']}); this test cannot show it is better or worse than simple records."),
        "top_by_value": [n for n in value.sort_values(ascending=False).index[:15]],
        "top_actual": [n for n in actual[actual["matches"] >= 5].sort_values("per_match", ascending=False).index[:15]],
    }
    path = ROOT / "artifacts" / "evaluation" / "value_check.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
