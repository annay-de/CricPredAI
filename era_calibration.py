"""Fit the era-shift scale: simulated totals should follow real season averages.

Simulates three pairs of current sides at three grounds in each season's
scoring level and compares the mean first innings with the real season
average. The scale is chosen so the ratio of simulated to real does not drift
with the era (fitted: 0.75, where the ratio's slope against run rate crosses 0).

    python era_calibration.py 1.0 0.8 0.75 0.7
"""
import json, sys
import numpy as np
sys.path.insert(0, ".")
from simulator import load_artifacts
from engine import TeamPlan, Conditions, simulate_match_batch, distribution_frame
meta, _r, models = load_artifacts("lifetime")[:3]
t = json.load(open("artifacts/teams.json"))["teams"]
pairs = [("Mumbai Indians", "Chennai Super Kings"), ("Rajasthan Royals", "Punjab Kings"), ("Delhi Capitals", "Gujarat Titans")]
venues = ["Wankhede Stadium", "Eden Gardens", "Arun Jaitley Stadium"]
env = meta["season_environment"]; seasons = ["2009", "2011", "2013", "2016", "2019", "2022", "2023", "2024", "2026"]
out = {}
for scale in [float(x) for x in sys.argv[1:]]:
    meta["era_shift_scale"] = scale; sims = []
    for s in seasons:
        totals = []
        for (a, b), v in zip(pairs, venues):
            A = TeamPlan(a, t[a]["xi"], t[a]["bowlers"]); B = TeamPlan(b, t[b]["xi"], t[b]["bowlers"])
            c = Conditions(venue=v, toss_winner=a, toss_decision="bat", env_rpo=env[s]["rpo"], impact_rule=bool(env[s]["impact_era"]), impact_era=env[s]["impact_era"])
            totals.append(distribution_frame(simulate_match_batch(A, B, models, meta, "xgboost", c, range(1, 101)))["first_runs"].mean())
        sims.append(float(np.mean(totals)))
    real = [env[s]["first_innings_avg"] for s in seasons]
    ratio = np.array(sims) / np.array(real)
    out[scale] = {"sim": [round(x, 1) for x in sims], "ratio_spread": round(float(ratio.max() - ratio.min()), 3),
                  "ratio_slope_vs_rpo": round(float(np.polyfit([env[s]["rpo"] for s in seasons], ratio, 1)[0]), 4)}
    print(scale, out[scale], flush=True)
print("real", [env[s]["first_innings_avg"] for s in seasons])
