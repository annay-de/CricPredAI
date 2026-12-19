"""Legends: every IPL player at their peak, measured from data.

1. Value of a season. For batters: runs per ball faced minus dismissals per
   ball times the cost of a wicket. For bowlers: wickets per ball times the
   cost of a wicket minus runs conceded per ball. The cost of a wicket is
   measured, not chosen: from every IPL innings, the expected runs still to
   come from each state (balls left, wickets down), and how much that falls
   when one more wicket is down, averaged over the balls actually played.
   Each season is compared with the league that season, so a 2010 season is
   judged against 2010 bowlers.
2. Small samples. A season's figures are pulled towards the player's career
   figures by an amount fitted to how well one season predicts the next
   (empirical shrinkage). One six in one over barely moves anyone; a full
   season moves a player most of the way.
3. Peak. The player's three best seasons by that value, pooled. Players with
   fewer seasons use what they have.
4. Profile. Ratios of the peak to the player's career (both era-adjusted):
   scoring and dismissals for batters, economy and wickets for bowlers. The
   simulator applies them on top of the all-time model in the Legends era.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PEAK_SEASONS = 3


def wicket_cost(df: pd.DataFrame) -> float:
    """Average fall in expected remaining runs when one more wicket is down."""
    ipl = df[(df["league"] == "ipl") & (df["innings"] == 1)].copy()
    total = ipl.groupby("match_id")["runs_total"].transform("sum")
    ipl["future"] = total - ipl["team_runs"]
    ipl["bucket"] = (ipl["balls_remaining"] // 6).clip(0, 20)
    table = ipl.groupby(["bucket", "team_wicket"])["future"].agg(["mean", "size"])
    table = table[table["size"] >= 30]["mean"]
    costs, weights = [], []
    for (bucket, wickets), size in ipl.groupby(["bucket", "team_wicket"]).size().items():
        if (bucket, wickets) in table.index and (bucket, wickets + 1) in table.index:
            costs.append(table[(bucket, wickets)] - table[(bucket, wickets + 1)])
            weights.append(size)
    return float(np.average(costs, weights=weights))


def _season_table(df: pd.DataFrame, role: str) -> pd.DataFrame:
    ipl = df[df["league"] == "ipl"].copy()
    ipl["season"] = ipl["date"].dt.year
    if role == "batter":
        ipl["balls"] = ipl["_ball_faced"]
        ipl["runs"] = ipl["runs_batter"]
        ipl["outs"] = ipl["_wicket"].eq(1) & ipl["player_out"].fillna("").astype(str).eq(ipl["batter"].astype(str))
    else:
        ipl["balls"] = ipl["valid_ball"]
        ipl["runs"] = ipl["runs_bowler"]
        ipl["outs"] = ipl["_bowler_wicket"]
    ipl["outs"] = ipl["outs"].astype(float)
    league = ipl.groupby("season")[["balls", "runs", "outs"]].sum()
    league["rpb"] = league["runs"] / league["balls"]
    league["opb"] = league["outs"] / league["balls"]
    player = ipl.groupby([role, "season"])[["balls", "runs", "outs"]].sum().reset_index()
    player = player[player["balls"] > 0]
    player["exp_runs"] = player["season"].map(league["rpb"]) * player["balls"]
    player["exp_outs"] = player["season"].map(league["opb"]) * player["balls"]
    return player.rename(columns={role: "player"})


def _fit_shrinkage(table: pd.DataFrame, observed: str, expected: str) -> float:
    """Pseudo-count k, in balls, minimising the error of predicting a player's
    next season ratio from this season's ratio shrunk towards the rest of his
    career (itself shrunk towards the league)."""
    t = table.sort_values(["player", "season"]).copy()
    career = t.groupby("player")[[observed, expected]].transform("sum")
    rest_obs = career[observed] - t[observed]
    rest_exp = career[expected] - t[expected]
    t["next_obs"] = t.groupby("player")[observed].shift(-1)
    t["next_exp"] = t.groupby("player")[expected].shift(-1)
    pairs = t.dropna(subset=["next_obs"])
    pairs = pairs[pairs["next_exp"] > 0]
    target = pairs["next_obs"] / pairs["next_exp"]
    weight = pairs["next_exp"]
    per_ball = (pairs[expected] / pairs["balls"]).to_numpy()
    best_k, best_err = 0.0, np.inf
    for k in [10, 20, 40, 60, 90, 130, 180, 250, 350, 500, 700, 1000, 1400, 2000, 3000, 4000]:
        kk = k * per_ball
        prior = (rest_obs.loc[pairs.index] + kk) / (rest_exp.loc[pairs.index] + kk)
        shrunk = (pairs[observed] + kk * prior) / (pairs[expected] + kk)
        err = float(np.average((shrunk - target) ** 2, weights=weight))
        if err < best_err:
            best_k, best_err = k, err
    return best_k


def build(df: pd.DataFrame) -> dict:
    cost = wicket_cost(df)
    out = {"wicket_cost_runs": round(cost, 3), "peak_seasons": PEAK_SEASONS, "batters": {}, "bowlers": {}, "shrinkage": {}}
    for role, key in (("batter", "batters"), ("bowler", "bowlers")):
        t = _season_table(df, role)
        k_runs = _fit_shrinkage(t, "runs", "exp_runs")
        k_outs = _fit_shrinkage(t, "outs", "exp_outs")
        out["shrinkage"][role] = {"runs_balls": k_runs, "outs_balls": k_outs}
        rpb = t["exp_runs"] / t["balls"]
        opb = t["exp_outs"] / t["balls"]
        t["k_r"] = k_runs * rpb
        t["k_o"] = k_outs * opb
        career = t.groupby("player")[["runs", "exp_runs", "outs", "exp_outs", "balls", "k_r", "k_o"]].agg(
            {"runs": "sum", "exp_runs": "sum", "outs": "sum", "exp_outs": "sum", "balls": "sum", "k_r": "mean", "k_o": "mean"})
        # career figures, themselves pulled towards the league for short careers
        career["run_ratio"] = (career["runs"] + career["k_r"]) / (career["exp_runs"] + career["k_r"])
        career["out_ratio"] = (career["outs"] + career["k_o"]) / (career["exp_outs"] + career["k_o"])
        t = t.join(career[["run_ratio", "out_ratio"]], on="player")
        t["run_s"] = (t["runs"] + t["k_r"] * t["run_ratio"]) / (t["exp_runs"] + t["k_r"])
        t["out_s"] = (t["outs"] + t["k_o"] * t["out_ratio"]) / (t["exp_outs"] + t["k_o"])
        sign = 1.0 if role == "batter" else -1.0
        # runs above the league per ball, dismissals charged at the measured cost
        t["value"] = sign * ((t["run_s"] - 1) * rpb - (t["out_s"] - 1) * opb * cost)
        for player, g in t.groupby("player"):
            peak = g.nlargest(PEAK_SEASONS, "value")
            runs, exp_runs = peak["runs"].sum(), peak["exp_runs"].sum()
            outs, exp_outs = peak["outs"].sum(), peak["exp_outs"].sum()
            c = career.loc[player]
            peak_run = (runs + c["k_r"] * c["run_ratio"]) / (exp_runs + c["k_r"])
            peak_out = (outs + c["k_o"] * c["out_ratio"]) / (exp_outs + c["k_o"])
            out[key][player] = {
                "seasons": [int(s) for s in sorted(peak["season"])],
                "run": round(float(peak_run / max(c["run_ratio"], 1e-6)), 4),
                "out": round(float(peak_out / max(c["out_ratio"], 1e-6)), 4),
                "balls": int(peak["balls"].sum()),
            }
    return out
