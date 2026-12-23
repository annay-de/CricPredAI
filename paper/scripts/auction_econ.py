"""What do IPL prices reward? Hedonic regressions on the 2027 mini auction
(December 2026) and 2027 retentions, and whether the simulator's player value
carries information that prices do not already reflect.

Also writes a pre-registration file: every listed or retained player's
simulated value and price, fixed before the 2027 season, so the forward test
(does value or price better predict 2027 output?) can be run afterwards.

    python paper/scripts/auction_econ.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, ROOT, save  # noqa: E402


def features(p: dict) -> dict:
    rec = p.get("records") or {}
    bat, bowl = rec.get("bat") or {}, rec.get("bowl") or {}
    latest = rec.get("latest") or {}
    lb, lw = latest.get("bat") or {}, latest.get("bowl") or {}
    return {
        "name": p["name"], "official": p.get("official_name", p["name"]), "role": p["role"], "age": p.get("age"),
        "overseas": int(bool(p.get("overseas"))), "value": p.get("value", 0.0), "new": int(bool(p.get("new"))),
        "ipl_matches": rec.get("matches", 0) or 0,
        "career_sr": 100 * bat.get("runs", 0) / bat["balls"] if bat.get("balls", 0) >= 60 else np.nan,
        "career_runs_pi": bat.get("runs", 0) / bat["innings"] if bat.get("innings", 0) >= 5 else np.nan,
        "career_econ": 6 * bowl.get("runs", 0) / bowl["balls"] if bowl.get("balls", 0) >= 120 else np.nan,
        "career_wkts_pm": bowl.get("wickets", 0) / max(1, rec.get("matches", 1)) if bowl else np.nan,
        "last_runs": lb.get("runs", 0) if latest.get("season") == 2026 else 0,
        "last_wkts": lw.get("wickets", 0) if latest.get("season") == 2026 else 0,
        "played_2026": int(latest.get("season") == 2026),
        "base": p.get("base"), "retained_price": p.get("retained_price"), "retained_by": p.get("retained_by"),
    }


def ols(formula: str, data: pd.DataFrame) -> dict:
    fit = smf.ols(formula, data=data).fit(cov_type="HC3")
    return {"n": int(fit.nobs), "r2": float(fit.rsquared), "adj_r2": float(fit.rsquared_adj),
            "coef": {k: {"b": float(v), "se": float(fit.bse[k]), "p": float(fit.pvalues[k])} for k, v in fit.params.items()}}


def main() -> None:
    pool = json.loads((ROOT / "artifacts" / "auction" / "pool_mini2027.json").read_text())
    frame = pd.DataFrame([features(p) for p in pool["players"]])
    listing = pd.read_csv(ROOT / "Data" / "ipl2027_auction_list.csv")
    a = listing.merge(frame, left_on="model_name", right_on="name", how="left", suffixes=("", "_pool"))
    a["sold"] = (a["result"] == "sold").astype(int)
    a["called"] = (a["result"] != "not called").astype(int)
    a["log_base"] = np.log(a["base_lakh"])
    a["log_price"] = np.log(a["sold_lakh"])
    a["premium"] = a["log_price"] - a["log_base"]
    a["ipl_matches_pool"] = a["ipl_matches_pool"].fillna(0)
    a["played_2026"] = a["played_2026"].fillna(0)
    a["log_matches"] = np.log1p(a["ipl_matches_pool"])
    a["overseas_l"] = (a["overseas"].astype(str).str.lower() == "yes").astype(int)
    a["value_pts"] = 100 * a["value"].fillna(0)  # wins per match, in percentage points
    a["uncapped"] = a["set"].str.startswith("U").astype(int)
    a["role_set"] = a["set"].str.replace(r"^U", "", regex=True).str.replace(r"\d+$", "", regex=True)
    out = {"counts": {"listed": int(len(a)), "called": int(a["called"].sum()), "sold": int(a["sold"].sum()),
                      "with_ipl_history": int((a["ipl_matches_pool"].fillna(0) > 0).sum())}}

    sold = a[a["sold"] == 1].copy()
    out["price_rank_corr"] = {
        "value_vs_price_sold": float(stats.spearmanr(sold["value_pts"], sold["sold_lakh"])[0]),
        "base_vs_price_sold": float(stats.spearmanr(sold["base_lakh"], sold["sold_lakh"])[0]),
        "matches_vs_price_sold": float(stats.spearmanr(sold["ipl_matches_pool"].fillna(0), sold["sold_lakh"])[0]),
    }
    hist = sold[sold["ipl_matches_pool"].fillna(0) > 0]
    out["price_rank_corr"]["value_vs_price_sold_with_history"] = float(stats.spearmanr(hist["value_pts"], hist["sold_lakh"])[0])
    out["price_rank_corr"]["n_sold_with_history"] = int(len(hist))
    out["hedonic_auction"] = {
        "base_only": ols("log_price ~ log_base", sold),
        "observables": ols("log_price ~ log_base + overseas_l + uncapped + log_matches + played_2026 + C(role_set)", sold),
        "observables_plus_value": ols("log_price ~ log_base + overseas_l + uncapped + log_matches + played_2026 + C(role_set) + value_pts", sold),
        "history_only_plus_value": ols("log_price ~ log_base + overseas_l + log_matches + value_pts", sold[sold["ipl_matches_pool"] > 0]),
    }
    # being bought at all (among called players): linear probability model, HC3
    called = a[a["called"] == 1]
    out["sold_given_called"] = {
        "observables": ols("sold ~ log_base + overseas_l + uncapped + log_matches + played_2026 + C(role_set)", called),
        "observables_plus_value": ols("sold ~ log_base + overseas_l + uncapped + log_matches + played_2026 + C(role_set) + value_pts", called),
    }

    # retentions: prices negotiated within franchise slabs
    r = frame[frame["retained_price"].notna()].copy()
    r["log_price"] = np.log(r["retained_price"])
    r["log_matches"] = np.log1p(r["ipl_matches"])
    r["value_pts"] = 100 * r["value"]
    out["retained"] = {
        "n": int(len(r)),
        "value_vs_price_spearman": float(stats.spearmanr(r["value_pts"], r["retained_price"])[0]),
        "matches_vs_price_spearman": float(stats.spearmanr(r["ipl_matches"], r["retained_price"])[0]),
        "observables": ols("log_price ~ overseas + log_matches + played_2026 + C(role) + C(retained_by)", r),
        "observables_plus_value": ols("log_price ~ overseas + log_matches + played_2026 + C(role) + C(retained_by) + value_pts", r),
    }
    save("auction_econ.json", out)

    # pre-registration of the forward test
    prereg = pd.concat([
        a.assign(source="auction")[["official", "model_name", "source", "set", "base_lakh", "result", "sold_to", "sold_lakh", "value_pts", "ipl_matches_pool"]]
        .rename(columns={"model_name": "model_name", "sold_lakh": "price_lakh", "ipl_matches_pool": "ipl_matches"}),
        r.assign(source="retained", set="", result="retained", base_lakh=np.nan)[["official", "name", "source", "set", "base_lakh", "result", "retained_by", "retained_price", "value_pts", "ipl_matches"]]
        .rename(columns={"name": "model_name", "retained_by": "sold_to", "retained_price": "price_lakh"}),
    ], ignore_index=True)
    path = RESULTS / "preregistration_2027.csv"
    prereg.to_csv(path, index=False)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (RESULTS / "preregistration_2027.md").write_text(
        "# Pre-registered forward test for IPL 2027\n\n"
        f"File: `preregistration_2027.csv` ({len(prereg)} players), SHA-256 `{digest}`.\n"
        "Fixed in December 2026, after the 2027 mini auction and before the 2027 season.\n\n"
        "Hypotheses, to be tested once the 2027 season ends:\n\n"
        "1. H1: among players who play at least 5 matches in 2027, the rank correlation between simulated value (`value_pts`) and "
        "realised contribution (runs added per match by the same replacement-level method as `value_check.py`) is positive.\n"
        "2. H2: the price (`price_lakh`; auction price or retention price) predicts realised contribution better than simulated value "
        "(difference in Spearman correlations, bootstrap 95% interval).\n"
        "3. H3: conditional on price, simulated value adds no predictive power (coefficient on value in a regression of realised "
        "contribution on log price and value).\n\n"
        "Primary sample: all players in the file who play at least 5 matches. No other tests will be reported as confirmatory.\n")
    print(json.dumps(out, indent=1)[:5000])


if __name__ == "__main__":
    main()
