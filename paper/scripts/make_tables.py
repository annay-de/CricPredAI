"""Turn the result files into LaTeX tables and macros, so no number in the
paper is typed by hand.

    python paper/scripts/make_tables.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, ROOT, cluster_bootstrap, dm_test, save  # noqa: E402

TABLES = ROOT / "paper" / "tables"


def j(name):
    return json.loads((RESULTS / name).read_text())


def f(x, d=3):
    return f"{x:.{d}f}"


def pv(p):
    return "$<0.001$" if p < 0.001 else f"{p:.3f}"


def macro(lines, name, value):
    lines.append(f"\\newcommand{{\\{name}}}{{{value}}}")


def main() -> None:
    TABLES.mkdir(parents=True, exist_ok=True)
    ball, match, players, econ = j("ball_stats.json"), j("match_stats.json"), j("player_season.json"), j("auction_econ.json")
    m = []

    # ---------------- Table: per-ball log loss by season
    rows = [("Empirical frequencies", "baseline_prior:model"), ("Linear (SGD logistic)", "sgd_logistic:model"),
            ("Gradient boosting", "xgboost:model"), ("Gradient boosting + layers", "xgboost:shipped"),
            ("Calibrated blend + layers", "calibrated_blend:shipped")]
    lines = [r"\begin{tabular}{lcccc}", r"\toprule", r"Model & 2024 & 2025 & 2026 & Pooled \\", r"\midrule"]
    for label, key in rows:
        cells = []
        for s in ("2024", "2025", "2026"):
            cells.append(f(ball["by_season"][s][key]["mean"], 4))
        p = ball["pooled"][key]
        cells.append(f"{f(p['mean'], 4)} [{f(p['lo'], 3)}, {f(p['hi'], 3)}]")
        lines.append(f"{label} & " + " & ".join(cells) + r" \\")
    lines += [r"\midrule", r"Deliveries & " + " & ".join(f"{ball['deliveries'][s]['balls']:,}" for s in ("2024", "2025", "2026", "pooled")) + r" \\",
              r"Matches & " + " & ".join(str(ball['deliveries'][s]['matches']) for s in ("2024", "2025", "2026", "pooled")) + r" \\",
              r"\bottomrule", r"\end{tabular}"]
    (TABLES / "ball_logloss.tex").write_text("\n".join(lines))
    gain = ball["dm_vs_baseline"]["pooled"]["xgboost:shipped"]
    macro(m, "BallGain", f(-gain["mean_diff"], 4))
    macro(m, "BallGainT", f(abs(gain["t"]), 1))
    macro(m, "BallXgbShipped", f(ball["pooled"]["xgboost:shipped"]["mean"], 4))
    macro(m, "BallBaseline", f(ball["pooled"]["baseline_prior:model"]["mean"], 4))
    macro(m, "BallXgbVsSgd", f(-ball["dm_models"]["pooled"]["xgboost_vs_sgd"]["mean_diff"], 4))
    macro(m, "BallBlendVsXgb", f(ball["dm_models"]["pooled"]["blend_vs_xgboost"]["mean_diff"], 4))
    macro(m, "Balls", f"{ball['deliveries']['pooled']['balls']:,}")

    # ---------------- Table: layers (pooled DM, xgboost)
    L = ball["dm_layers"]["pooled"]
    names = {"style": "Batter--bowler style matchup", "environment": "Season scoring environment", "venue": "Venue effects", "head_to_head": "Head-to-head record"}
    lines = [r"\begin{tabular}{lcccc}", r"\toprule",
             r" & \multicolumn{2}{c}{Added alone} & \multicolumn{2}{c}{Dropped from shipped} \\",
             r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}", r"Layer & $\Delta$ log loss & $p$ & $\Delta$ log loss & $p$ \\", r"\midrule"]
    for layer, label in names.items():
        a, d = L[f"xgboost:only_{layer}_vs_model"], L[f"xgboost:drop_{layer}_vs_shipped"]
        dd = (f"{d['mean_diff']*1e4:+.1f}", pv(d["p_two_sided"])) if layer != "head_to_head" else ("0 (off)", "--")
        lines.append(f"{label} & {a['mean_diff']*1e4:+.1f} & {pv(a['p_two_sided'])} & {dd[0]} & {dd[1]} \\\\")
    s = L["xgboost:shipped_vs_model"]
    lines += [r"\midrule", f"All shipped layers vs none & \\multicolumn{{2}}{{c}}{{{s['mean_diff']*1e4:+.1f}}} & \\multicolumn{{2}}{{c}}{{{pv(s['p_two_sided'])}}} \\\\",
              r"\bottomrule", r"\end{tabular}"]
    (TABLES / "layers.tex").write_text("\n".join(lines))
    macro(m, "LayersGain", f"{-s['mean_diff']*1e4:.1f}")

    # ---------------- Table: decomposition
    dpath = RESULTS / "decompose_losses.parquet"
    if dpath.exists():
        d = pd.read_parquet(dpath)
        bl = pd.read_parquet(RESULTS / "ball_losses.parquet")[["season", "match_id", "baseline_prior:model", "xgboost:shipped"]]
        d = d.reset_index(drop=True)
        bl = bl.reset_index(drop=True)
        assert (d["match_id"].to_numpy() == bl["match_id"].to_numpy()).all()
        d["baseline"] = bl["baseline_prior:model"]
        d["shipped"] = bl["xgboost:shipped"]
        cols = ["baseline", "state", "context", "identity", "shipped"]
        res, steps = {}, {}
        for scope, g in [("pooled", d)] + [(str(s), x) for s, x in d.groupby("season")]:
            res[scope] = cluster_bootstrap(g, g["match_id"].to_numpy(), cols, b=2000)
            c = g["match_id"].to_numpy()
            steps[scope] = {"state_vs_baseline": dm_test(g["state"], g["baseline"], c), "context_vs_state": dm_test(g["context"], g["state"], c),
                            "identity_vs_context": dm_test(g["identity"], g["context"], c), "shipped_vs_identity": dm_test(g["shipped"], g["identity"], c)}
        save("decompose_stats.json", {"means": res, "steps": steps})
        total = res["pooled"]["baseline"]["mean"] - res["pooled"]["shipped"]["mean"]
        lines = [r"\begin{tabular}{lccccc}", r"\toprule", r"Information set & 2024 & 2025 & 2026 & Pooled & Share of gain \\", r"\midrule"]
        labels = {"baseline": "Outcome frequencies only", "state": "+ match situation", "context": "+ venue, toss, handedness, bowler type",
                  "identity": "+ batter, bowler and team identities", "shipped": "Shipped model (+ form, recency, layers)"}
        prev = None
        for col in cols:
            cells = [f(res[s][col]["mean"], 4) for s in ("2024", "2025", "2026", "pooled")]
            share = "" if prev is None else f"{100 * (res['pooled'][prev]['mean'] - res['pooled'][col]['mean']) / total:.0f}\\%"
            lines.append(f"{labels[col]} & " + " & ".join(cells) + f" & {share} \\\\")
            prev = col
        lines += [r"\bottomrule", r"\end{tabular}"]
        (TABLES / "decompose.tex").write_text("\n".join(lines))
        for k, name in (("state", "DecState"), ("context", "DecContext"), ("identity", "DecIdentity")):
            pass
        sh = lambda a, b: 100 * (res["pooled"][a]["mean"] - res["pooled"][b]["mean"]) / total
        macro(m, "DecShareState", f"{sh('baseline', 'state'):.0f}")
        macro(m, "DecShareContext", f"{sh('state', 'context'):.0f}")
        macro(m, "DecShareIdentity", f"{sh('context', 'identity'):.0f}")
        macro(m, "DecShareShipped", f"{sh('identity', 'shipped'):.0f}")
        geo = lambda col: float(np.exp(-res["pooled"][col]["mean"]))
        macro(m, "GeoShipped", f(geo("shipped"), 3))
        macro(m, "GeoBaseline", f(geo("baseline"), 3))
        macro(m, "GeoIdentity", f(100 * (geo("identity") - geo("context")), 1))

    # ---------------- Table: win probability
    W = match["win_scores"]
    rows = [("Simulator", "simulator"), ("Coin flip", "coin_flip"), ("Batting-first base rate", "bat_first_rate"),
            ("Elo, frozen at season start", "elo_frozen"), ("Elo, updated within season", "elo_live"), ("Average of simulator and frozen Elo", "simulator_elo_average")]
    lines = [r"\begin{tabular}{lccc}", r"\toprule", r"Forecast & Brier & Log loss & Accuracy \\", r"\midrule"]
    for label, key in rows:
        w = W[key]
        acc = "--" if key in ("coin_flip",) else f"{f(w['accuracy']['mean'])}"
        lines.append(f"{label} & {f(w['brier']['mean'])} [{f(w['brier']['lo'])}, {f(w['brier']['hi'])}] & {f(w['log_loss']['mean'])} & {acc} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (TABLES / "win.tex").write_text("\n".join(lines))
    dm = match["win_dm"]
    macro(m, "WinN", match["matches"]["settled"])
    macro(m, "WinBrierSim", f(W["simulator"]["brier"]["mean"]))
    macro(m, "WinBrierEloFrozen", f(W["elo_frozen"]["brier"]["mean"]))
    macro(m, "WinDMSimCoinP", f(dm["simulator_vs_coin_flip"]["brier"]["p_two_sided"], 2))
    macro(m, "WinDMSimEloP", f(dm["simulator_vs_elo_frozen"]["brier"]["p_two_sided"], 2))
    macro(m, "WinDMEloCoinP", f(dm["elo_frozen_vs_coin_flip"]["brier"]["p_two_sided"], 2))
    macro(m, "WinDMAvgSimP", f(dm["simulator_elo_average_vs_simulator"]["brier"]["p_two_sided"], 3))
    fav = match["favourite"]
    macro(m, "FavWon", fav["won"]); macro(m, "FavShare", f"{100*fav['share']:.1f}"); macro(m, "FavP", f(fav["binom_p_two_sided_vs_half"], 2))
    macro(m, "FavLo", f"{100*fav['wilson_ci'][0]:.1f}"); macro(m, "FavHi", f"{100*fav['wilson_ci'][1]:.1f}")
    sc = match["self_consistency"]
    macro(m, "SCAcc", f"{100*sc['expected_accuracy']:.1f}"); macro(m, "SCAccLo", f"{100*sc['accuracy_95'][0]:.1f}"); macro(m, "SCAccHi", f"{100*sc['accuracy_95'][1]:.1f}")
    macro(m, "SCBrier", f(sc["expected_brier"])); macro(m, "SCBrierLo", f(sc["brier_95"][0])); macro(m, "SCBrierHi", f(sc["brier_95"][1]))
    rc = match["recalibration"]["simulator"]
    macro(m, "RecalSlope", f(rc["slope"], 2)); macro(m, "RecalLo", f(rc["slope_ci"][0], 2)); macro(m, "RecalHi", f(rc["slope_ci"][1], 2))
    rce = match["recalibration"]["elo_frozen"]
    macro(m, "RecalEloSlope", f(rce["slope"], 2)); macro(m, "RecalEloLo", f(rce["slope_ci"][0], 2)); macro(m, "RecalEloHi", f(rce["slope_ci"][1], 2))
    sp = match["spread"]
    macro(m, "SpreadSim", f(sp["simulator"]["sd"])); macro(m, "SpreadElo", f(sp["elo_frozen"]["sd"]))
    macro(m, "SimOutside", f"{100*sp['simulator']['share_outside_40_60']:.0f}")
    mu = match["murphy"]["simulator"]
    macro(m, "MurphyRel", f(mu["reliability"], 4)); macro(m, "MurphyRes", f(mu["resolution"], 4)); macro(m, "MurphyUnc", f(mu["uncertainty"], 4))
    pw = match["power"]
    macro(m, "PowerFiftyFive", f"{pw['0.55']:,}"); macro(m, "PowerSixty", pw["0.60"]); macro(m, "PowerFiftyTwo", f"{pw['0.52']:,}")
    ef = match["elo_fit"]
    macro(m, "EloK", f(ef["k"], 1)); macro(m, "EloHome", f(ef["bat_first_offset"], 0)); macro(m, "EloCarry", f(ef["season_carry"], 2)); macro(m, "EloTrainN", ef["train_matches"])
    by = match["win_by_season"]
    for s, name in (("2024", "A"), ("2025", "B"), ("2026", "C")):
        macro(m, f"WinBrierSeason{name}", f(by[s]["simulator"]["brier"]))
        macro(m, f"WinAccSeason{name}", f"{100*by[s]['simulator']['accuracy']:.1f}")

    # ---------------- Table: totals
    T = match["totals"]
    rows = [("Simulator", "simulator"), ("Previous season's totals", "clim_prev_season"), ("Last three seasons, weighted", "clim_3_seasons"),
            ("Previous season, shifted to this season so far", "clim_prev_shifted_in_season"), ("Normal around venue mean", "normal_venue_mean")]
    lines = [r"\begin{tabular}{lccc}", r"\toprule", r"Forecast of first-innings total & CRPS (runs) & Skill vs it & DM $p$ \\", r"\midrule"]
    for label, key in rows:
        t = T[key]
        if key == "simulator":
            lines.append(f"{label} & {f(t['crps'], 2)} [{f(t['lo'], 1)}, {f(t['hi'], 1)}] & -- & -- \\\\")
        else:
            lines.append(f"{label} & {f(t['crps'], 2)} [{f(t['lo'], 1)}, {f(t['hi'], 1)}] & {100*match['totals_skill'][key]:+.1f}\\% & {f(match['totals_dm']['simulator_vs_'+key]['p_two_sided'], 2)} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (TABLES / "totals.tex").write_text("\n".join(lines))
    cov = match["coverage_80"]
    macro(m, "CovShare", f"{100*cov['share']:.1f}"); macro(m, "CovLo", f"{100*cov['wilson_ci'][0]:.1f}"); macro(m, "CovHi", f"{100*cov['wilson_ci'][1]:.1f}")
    macro(m, "PitChiP", f(match["pit"]["chi2_p"], 3)); macro(m, "PitTop", match["pit"]["counts"][-1])
    tb = match["totals_bias"]
    macro(m, "TotBias", f(tb["mean_error_sim"], 1)); macro(m, "TotCorr", f(tb["corr_sim_mean_actual"], 2))
    macro(m, "TotBiasAbs", f(abs(tb["mean_error_sim"]), 1))
    macro(m, "TotMaeSim", f(tb["mae_sim"], 1)); macro(m, "TotMaePrev", f(tb["mae_prev_mean"], 1))
    macro(m, "SimMatches", match["matches"]["simulated"])

    # ---------------- Table: player seasons
    lines = [r"\begin{tabular}{lcccc}", r"\toprule", r" & \multicolumn{2}{c}{Season runs (batters)} & \multicolumn{2}{c}{Season wickets (bowlers)} \\",
             r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}", r" & Simulator & History & Simulator & History \\", r"\midrule"]
    R, Wk = players["runs"], players["wickets"]
    for label, a, b in (("Pearson $r$, totals", "pearson_sim", "pearson_base"), ("Spearman $\\rho$, totals", "spearman_sim", "spearman_base"),
                        ("Pearson $r$, per match", "pearson_per_match_sim", "pearson_per_match_base"), ("Mean absolute error", "mae_sim", "mae_base"),
                        ("Mean error", "bias_sim", "bias_base")):
        d = 1 if "error" in label else 2
        lines.append(f"{label} & {f(R[a], d)} & {f(R[b], d)} & {f(Wk[a], d)} & {f(Wk[b], d)} \\\\")
    lines += [r"\midrule", f"Player-seasons & \\multicolumn{{2}}{{c}}{{{R['players']}}} & \\multicolumn{{2}}{{c}}{{{Wk['players']}}} \\\\", r"\bottomrule", r"\end{tabular}"]
    (TABLES / "players.tex").write_text("\n".join(lines))
    macro(m, "RunsMaeDiff", f(R["mae_diff_sim_minus_base"]["mean"], 1)); macro(m, "RunsMaeLo", f(R["mae_diff_sim_minus_base"]["lo"], 1)); macro(m, "RunsMaeHi", f(R["mae_diff_sim_minus_base"]["hi"], 1))
    macro(m, "WktMaeDiff", f(Wk["mae_diff_sim_minus_base"]["mean"], 2)); macro(m, "WktMaeLo", f(Wk["mae_diff_sim_minus_base"]["lo"], 2)); macro(m, "WktMaeHi", f(Wk["mae_diff_sim_minus_base"]["hi"], 2))

    # ---------------- Table: auction hedonic
    H = econ["hedonic_auction"]
    order = [("log_base", "log base price"), ("overseas_l", "Overseas"), ("uncapped", "Uncapped"), ("log_matches", "log(1 + IPL matches)"),
             ("played_2026", "Played in 2026"), ("value_pts", "Simulated value (pp of win prob.\\ per match)")]
    cols_h = [("base_only", "(1)"), ("observables", "(2)"), ("observables_plus_value", "(3)")]
    S = econ["sold_given_called"]
    lines = [r"\begin{tabular}{lccccc}", r"\toprule", r" & \multicolumn{3}{c}{log sale price} & \multicolumn{2}{c}{Sold $\mid$ called} \\",
             r"\cmidrule(lr){2-4}\cmidrule(lr){5-6}", r" & (1) & (2) & (3) & (4) & (5) \\", r"\midrule"]
    specs = [H["base_only"], H["observables"], H["observables_plus_value"], S["observables"], S["observables_plus_value"]]
    for key, label in order:
        cells, ses = [], []
        for sp_ in specs:
            c = sp_["coef"].get(key)
            if c is None:
                cells.append(""); ses.append("")
            else:
                star = "^{***}" if c["p"] < 0.01 else "^{**}" if c["p"] < 0.05 else "^{*}" if c["p"] < 0.1 else ""
                cells.append(f"${c['b']:.3f}{star}$"); ses.append(f"({c['se']:.3f})")
        lines.append(f"{label} & " + " & ".join(cells) + r" \\")
        lines.append(" & " + " & ".join(ses) + r" \\")
    lines += [r"\midrule", r"Role fixed effects & no & yes & yes & yes & yes \\",
              "Observations & " + " & ".join(str(sp_["n"]) for sp_ in specs) + r" \\",
              "Adjusted $R^2$ & " + " & ".join(f(sp_["adj_r2"]) for sp_ in specs) + r" \\", r"\bottomrule", r"\end{tabular}"]
    (TABLES / "auction.tex").write_text("\n".join(lines))
    c = econ["counts"]
    macro(m, "AucListed", c["listed"]); macro(m, "AucCalled", c["called"]); macro(m, "AucSold", c["sold"]); macro(m, "AucHist", c["with_ipl_history"])
    pr = econ["price_rank_corr"]
    macro(m, "RhoValuePrice", f(pr["value_vs_price_sold"], 2)); macro(m, "RhoBasePrice", f(pr["base_vs_price_sold"], 2))
    macro(m, "RhoValuePriceHist", f(pr["value_vs_price_sold_with_history"], 2)); macro(m, "NSoldHist", pr["n_sold_with_history"])
    macro(m, "BaseElasticity", f(H["base_only"]["coef"]["log_base"]["b"], 2)); macro(m, "BaseOnlyR", f(H["base_only"]["r2"], 2))
    macro(m, "BaseOnlyRPct", f"{100*H['base_only']['r2']:.0f}")
    r = econ["retained"]
    macro(m, "RetN", r["n"]); macro(m, "RetRhoValue", f(r["value_vs_price_spearman"], 2)); macro(m, "RetRhoMatches", f(r["matches_vs_price_spearman"], 2))
    rv = r["observables_plus_value"]["coef"]["value_pts"]
    macro(m, "RetValueB", f(rv["b"], 3)); macro(m, "RetValueP", f(rv["p"], 2))
    macro(m, "RetR", f(r["observables"]["adj_r2"], 2))
    v = json.loads((ROOT / "artifacts" / "evaluation" / "value_check.json").read_text())
    macro(m, "ValRho", f(v["rank_correlation_with_actual"][0]["simulated_value"], 3)); macro(m, "ValPrev", f(v["rank_correlation_with_actual"][0]["previous_season"], 3))
    macro(m, "ValThree", f(v["rank_correlation_with_actual"][0]["last_three_seasons"], 3)); macro(m, "ValSplit", f(v["split_half_reliability"]["spearman_odd_vs_even_matches"], 3))
    macro(m, "ValN", v["rank_correlation_with_actual"][0]["players"])
    (TABLES / "macros.tex").write_text("\n".join(m) + "\n")
    print("tables written:", sorted(p.name for p in TABLES.iterdir()))


if __name__ == "__main__":
    main()
