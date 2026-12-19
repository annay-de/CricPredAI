"""Who bowls the next over, learned from every IPL over.

A conditional logit: for each over, the captain picks one bowler from those
still allowed (not the previous over's bowler, overs left in the quota). The
probability of picking bowler j is proportional to exp(beta . x_j), where x_j
describes j at that moment: overs used, quota left against overs left, whether
j is continuing a spell from the other end, how j has gone in this match, and
j's history (share of overs in this phase, type, economy, wicket rate, usual
workload). History uses only seasons before the match, so the model is fitted
without hindsight.

    python bowling_model.py --data Data/ipl_cricsheet.csv --cutoff 2026-01-01 --out work/bowling_2026.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from data_pipeline import SPIN_KINDS, canonicalize_team, load_player_styles

PHASES = ["powerplay", "middle", "death"]
QUOTA = 4
FEATURES = [
    "used", "used_sq", "quota_left_ratio", "last_chance",
    "spell_continue", "spell_len",
    "share_pp", "share_mid", "share_death",
    "spin_pp", "spin_mid", "spin_death",
    "opener_pp",
    "match_econ_dev", "match_wkts",
    "hist_econ_rel", "hist_wkt_rel", "hist_workload", "no_history",
    "lefties_offspin", "lefties_leftspin", "lefties_wrist", "lefties_leftpace",
    "save_death",
]


def phase_of(over: int, overs: int = 20) -> str:
    if over < round(6 * overs / 20):
        return "powerplay"
    if over < round(16 * overs / 20):
        return "middle"
    return "death"


def over_table(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per bowled over: match, innings, over, bowling team, bowler,
    runs conceded by the bowler and wickets credited to him."""
    frame = raw.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame[frame["innings"].isin([1, 2])]
    bowler_wicket = frame["wicket_kind"].fillna("").astype(str)
    frame["_bw"] = (bowler_wicket.ne("") & ~bowler_wicket.isin(["run out", "retired hurt", "retired out", "obstructing the field"])).astype(int)
    grouped = frame.groupby(["match_id", "innings", "over"], sort=True).agg(
        date=("date", "first"), bowling_team=("bowling_team", "first"), bowler=("bowler", "first"),
        runs=("runs_bowler", "sum"), wkts=("_bw", "sum"),
        batter=("batter", "first"), non_striker=("non_striker", "first"),
    ).reset_index()
    grouped["bowling_team"] = grouped["bowling_team"].map(canonicalize_team)
    grouped["season"] = grouped["date"].dt.year
    return grouped


def history_tables(overs: pd.DataFrame, before_season: int | None = None) -> dict:
    """Per player usage history from seasons before `before_season` (all
    seasons when None): phase shares, economy and wicket rate relative to the
    league, overs per match."""
    data = overs if before_season is None else overs[overs["season"] < before_season]
    if data.empty:
        return {}
    data = data.assign(phase=[phase_of(int(o)) for o in data["over"]])
    league_econ = data["runs"].sum() / len(data)
    league_wkt = data["wkts"].sum() / len(data)
    out = {}
    for bowler, g in data.groupby("bowler"):
        n = len(g)
        counts = g["phase"].value_counts()
        prior = {"powerplay": 0.30, "middle": 0.50, "death": 0.20}
        # shrink phase shares towards the league's own split with 8 overs of weight
        league_split = data["phase"].value_counts(normalize=True)
        share = {p: float((counts.get(p, 0) + 8 * league_split.get(p, prior[p])) / (n + 8)) for p in PHASES}
        out[bowler] = {
            "share": share,
            "econ_rel": float(((g["runs"].sum() + 10 * league_econ) / (n + 10)) / league_econ),
            "wkt_rel": float(((g["wkts"].sum() + 10 * league_wkt) / (n + 10)) / league_wkt),
            "workload": float(n / g["match_id"].nunique()),
            "overs": int(n),
        }
    return out


def candidate_rows(overs: pd.DataFrame, history_by_season: dict, styles: dict, with_innings: bool = False):
    """Feature matrix X (rows = candidate at a decision), group ids, chosen
    flags (and, with_innings, the index of each row's innings in groupby order)."""
    rows, groups, chosen, innings_of = [], [], [], []
    gid = 0
    for k_inn, ((match_id, innings), g) in enumerate(overs.groupby(["match_id", "innings"], sort=False)):
        g = g.sort_values("over")
        season = int(g["season"].iloc[0])
        history = history_by_season.get(season, {})
        pool = list(dict.fromkeys(g["bowler"]))
        if len(pool) < 2:
            continue
        used = {b: 0 for b in pool}
        runs = {b: 0 for b in pool}
        wkts = {b: 0 for b in pool}
        sequence = []
        first_two = set()
        for row in g.itertuples(index=False):
            over = int(row.over)
            phase = phase_of(over)
            prev = sequence[-1] if sequence else None
            two_ago = sequence[-2] if len(sequence) >= 2 else None
            overs_left = 20 - over
            eligible = [b for b in pool if b != prev and used[b] < QUOTA]
            if row.bowler in eligible and len(eligible) >= 2:
                for b in eligible:
                    lefties = sum(styles.get(p, {}).get("hand") == "left" for p in (row.batter, row.non_striker))
                    rows.append(features(b, used[b], runs[b], wkts[b], phase, over, overs_left, b == two_ago,
                                         spell_length(sequence, b), b in first_two, history.get(b), styles, lefties))
                    groups.append(gid)
                    innings_of.append(k_inn)
                    chosen.append(b == row.bowler)
                gid += 1
            used[row.bowler] = used.get(row.bowler, 0) + 1
            runs[row.bowler] = runs.get(row.bowler, 0) + int(row.runs)
            wkts[row.bowler] = wkts.get(row.bowler, 0) + int(row.wkts)
            if over < 2:
                first_two.add(row.bowler)
            sequence.append(row.bowler)
    if with_innings:
        return np.array(rows, dtype=float), np.array(groups), np.array(chosen, dtype=bool), np.array(innings_of)
    return np.array(rows, dtype=float), np.array(groups), np.array(chosen, dtype=bool)


def spell_length(sequence: list, bowler: str) -> int:
    """Consecutive alternate overs the bowler has just bowled (current spell)."""
    length, k = 0, len(sequence) - 2
    while k >= 0 and sequence[k] == bowler:
        length += 1
        k -= 2
    return length


def features(bowler, used, runs, wkts, phase, over, overs_left, two_ago, spell, opener, history, styles, lefties=0) -> list:
    kind = styles.get(bowler, {}).get("kind", "unknown")
    spin = 1.0 if kind in SPIN_KINDS else 0.0
    hist = history or {}
    share = hist.get("share", {"powerplay": 0.30, "middle": 0.50, "death": 0.20})
    quota_left = QUOTA - used
    econ = runs / used if used else 0.0
    return [
        used, used * used, quota_left / max(1, overs_left), 1.0 if quota_left >= overs_left / 2 else 0.0,
        1.0 if two_ago else 0.0, float(spell),
        share["powerplay"] * (phase == "powerplay"), share["middle"] * (phase == "middle"), share["death"] * (phase == "death"),
        spin * (phase == "powerplay"), spin * (phase == "middle"), spin * (phase == "death"),
        1.0 if (opener and phase == "powerplay") else 0.0,
        (econ - 8.5) / 4.0 if used else 0.0, float(wkts),
        float(np.log(hist.get("econ_rel", 1.0))), float(np.log(hist.get("wkt_rel", 1.0))),
        float(hist.get("workload", 0.0)) / 4.0, 0.0 if history else 1.0,
        lefties * (kind == "off_spin"), lefties * (kind == "left_spin"), lefties * (kind == "wrist_spin"),
        lefties * (kind == "left_pace"),
        share["death"] * (phase != "death") * quota_left / max(1, overs_left - 4),
    ]


def _negative_log_likelihood(beta, X, groups, chosen, l2):
    u = X @ beta
    u = u - np.maximum.reduceat(u, _starts(groups))[groups]
    e = np.exp(u)
    denom = np.add.reduceat(e, _starts(groups))
    ll = u[chosen].sum() - np.log(denom).sum()
    p = e / denom[groups]
    grad = X[chosen].sum(axis=0) - np.add.reduceat(p[:, None] * X, _starts(groups)).sum(axis=0)
    return -ll + l2 * beta @ beta, -grad + 2 * l2 * beta


_STARTS_CACHE: dict = {}


def _starts(groups):
    key = id(groups)
    if key not in _STARTS_CACHE:
        _STARTS_CACHE.clear()
        _STARTS_CACHE[key] = np.flatnonzero(np.r_[True, groups[1:] != groups[:-1]])
    return _STARTS_CACHE[key]


def fit(X, groups, chosen, l2: float = 1.0) -> np.ndarray:
    result = minimize(_negative_log_likelihood, np.zeros(X.shape[1]), args=(X, groups, chosen, l2),
                      jac=True, method="L-BFGS-B")
    return result.x


def evaluate(beta, X, groups, chosen) -> dict:
    u = X @ beta
    starts = _starts(groups)
    u = u - np.maximum.reduceat(u, starts)[groups]
    e = np.exp(u)
    p = e / np.add.reduceat(e, starts)[groups]
    log_loss = -np.log(p[chosen]).mean()
    top1 = 0
    for s, t in zip(starts, list(starts[1:]) + [len(groups)]):
        top1 += chosen[s + int(np.argmax(p[s:t]))]
    sizes = np.diff(np.r_[starts, len(groups)])
    return {"decisions": int(len(starts)), "log_loss": float(log_loss), "top1": float(top1 / len(starts)),
            "uniform_log_loss": float(np.log(sizes).mean())}


def build(raw: pd.DataFrame, cutoff: str | None = None) -> tuple[dict, dict]:
    """Fit on overs before `cutoff` (all overs when None). Returns the model
    payload for metadata and a report including a held-out check when the
    cutoff leaves later overs."""
    overs = over_table(raw)
    styles = load_player_styles()
    seasons = sorted(overs["season"].unique())
    history_by_season = {int(s): history_tables(overs, int(s)) for s in seasons}
    cut = pd.Timestamp(cutoff) if cutoff else None
    train = overs if cut is None else overs[overs["date"] < cut]
    X, groups, chosen = candidate_rows(train, history_by_season, styles)
    beta = fit(X, groups, chosen)
    report = {"train": evaluate(beta, X, groups, chosen)}
    if cut is not None and (overs["date"] >= cut).any():
        Xh, gh, ch = candidate_rows(overs[overs["date"] >= cut], history_by_season, styles)
        report["holdout"] = evaluate(beta, Xh, gh, ch)
    last = int(train["season"].max()) + 1
    usage = history_tables(train)
    payload = {"features": FEATURES, "beta": [round(float(b), 6) for b in beta], "usage": usage,
               "fitted_through": str(train["date"].max().date()), "history_for_season": last}
    return payload, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("Data/ipl_cricsheet.csv"))
    parser.add_argument("--cutoff", default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    payload, report = build(pd.read_csv(args.data, low_memory=False), args.cutoff)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"model": payload, "report": report}, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    for name, b in zip(FEATURES, payload["beta"]):
        print(f"  {name:18s} {b:+.3f}")


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# captain-specific habits (tested; used only if they beat the shared model)
# ---------------------------------------------------------------------------

CAPTAIN_FEATURES = ["spin_pp", "spin_mid", "spin_death", "spell_continue", "share_death", "lefties_offspin", "match_econ_dev"]


def captain_index(overs: pd.DataFrame, captains: pd.DataFrame) -> tuple[np.ndarray, list]:
    """Captain of the bowling side for each (match, innings) group, in the
    order candidate_rows visits them; -1 when unknown."""
    table = captains.dropna(subset=["captain"])
    table = table[table["captain"] != ""]
    lookup = {(r.match_id, canonicalize_team(r.team)): r.captain for r in table.itertuples(index=False)}
    names = sorted(set(lookup.values()))
    pos = {n: i for i, n in enumerate(names)}
    out = []
    for (match_id, innings), g in overs.groupby(["match_id", "innings"], sort=False):
        out.append(pos.get(lookup.get((match_id, g["bowling_team"].iloc[0])), -1))
    return np.array(out), names


def _expand(groups_cap: np.ndarray, groups: np.ndarray) -> np.ndarray:
    return groups_cap[groups]


def fit_with_captains(X, groups, chosen, row_cap, n_captains, beta0, l2_cap: float = 20.0):
    cols = [FEATURES.index(f) for f in CAPTAIN_FEATURES]
    Xc = X[:, cols]
    known = row_cap >= 0
    k = len(cols)
    starts = _starts(groups)

    def nll(theta):
        beta, gamma = theta[: X.shape[1]], theta[X.shape[1]:].reshape(n_captains, k)
        u = X @ beta
        u[known] += np.einsum("ij,ij->i", Xc[known], gamma[row_cap[known]])
        u = u - np.maximum.reduceat(u, starts)[groups]
        e = np.exp(u)
        denom = np.add.reduceat(e, starts)
        p = e / denom[groups]
        ll = u[chosen].sum() - np.log(denom).sum()
        resid = chosen.astype(float) - p
        g_beta = X.T @ resid
        g_gamma = np.zeros((n_captains, k))
        np.add.at(g_gamma, row_cap[known], resid[known, None] * Xc[known])
        loss = -ll + 1.0 * beta @ beta + l2_cap * (gamma * gamma).sum()
        grad = np.r_[-g_beta + 2 * beta, (-g_gamma + 2 * l2_cap * gamma).ravel()]
        return loss, grad

    theta0 = np.r_[beta0, np.zeros(n_captains * k)]
    result = minimize(nll, theta0, jac=True, method="L-BFGS-B")
    return result.x[: X.shape[1]], result.x[X.shape[1]:].reshape(n_captains, k)


def evaluate_with_captains(beta, gamma, X, groups, chosen, row_cap) -> dict:
    cols = [FEATURES.index(f) for f in CAPTAIN_FEATURES]
    u = X @ beta
    known = row_cap >= 0
    u[known] += np.einsum("ij,ij->i", X[known][:, cols], gamma[row_cap[known]])
    starts = _starts(groups)
    u = u - np.maximum.reduceat(u, starts)[groups]
    e = np.exp(u)
    p = e / np.add.reduceat(e, starts)[groups]
    return {"log_loss": float(-np.log(p[chosen]).mean())}


def captain_test(raw: pd.DataFrame, captains: pd.DataFrame, cutoff: str) -> dict:
    overs = over_table(raw)
    styles = load_player_styles()
    history_by_season = {int(s): history_tables(overs, int(s)) for s in sorted(overs["season"].unique())}
    cut = pd.Timestamp(cutoff)
    out = {}
    parts = {}
    for name, part in (("train", overs[overs["date"] < cut]), ("holdout", overs[overs["date"] >= cut])):
        X, groups, chosen, inn = candidate_rows(part, history_by_season, styles, with_innings=True)
        cap_by_innings, names = captain_index(part, captains)
        parts[name] = (X, groups, chosen, cap_by_innings[inn], names)
    X, groups, chosen, row_cap, names_tr = parts["train"]
    pos = {n: i for i, n in enumerate(names_tr)}
    beta = fit(X, groups, chosen)
    beta_c, gamma = fit_with_captains(X, groups, chosen, row_cap, len(names_tr), beta)
    Xh, gh, ch, cap_h, names_h = parts["holdout"]
    row_h = np.array([pos.get(names_h[c], -1) if c >= 0 else -1 for c in cap_h])
    out["shared"] = evaluate(beta, Xh, gh, ch)["log_loss"]
    out["with_captains"] = evaluate_with_captains(beta_c, gamma, Xh, gh, ch, row_h)["log_loss"]
    known = row_h >= 0
    out["holdout_rows_with_known_captain"] = float(known.mean())
    out["captains"] = {n: dict(zip(CAPTAIN_FEATURES, map(lambda v: round(float(v), 3), gamma[i]))) for i, n in enumerate(names_tr)}
    return out


# ---------------------------------------------------------------------------
# production fit and the simulation-side allocator
# ---------------------------------------------------------------------------

def build_production(raw: pd.DataFrame, captains: pd.DataFrame | None, cutoff: str | None = None) -> dict:
    """Shared coefficients plus captain habits, fitted on all overs before
    `cutoff` (all overs when None); usage history covers the same overs."""
    overs = over_table(raw)
    cut = pd.Timestamp(cutoff) if cutoff else None
    train = overs if cut is None else overs[overs["date"] < cut]
    styles = load_player_styles()
    history_by_season = {int(s): history_tables(overs, int(s)) for s in sorted(train["season"].unique())}
    X, groups, chosen, inn = candidate_rows(train, history_by_season, styles, with_innings=True)
    beta = fit(X, groups, chosen)
    payload = {"features": FEATURES, "beta": [round(float(b), 6) for b in beta], "usage": history_tables(train),
               "fitted_through": str(train["date"].max().date()), "captain_features": CAPTAIN_FEATURES, "captains": {}}
    if captains is not None and len(captains):
        cap_by_innings, names = captain_index(train, captains)
        row_cap = cap_by_innings[inn]
        beta_c, gamma = fit_with_captains(X, groups, chosen, row_cap, len(names), beta)
        payload["beta"] = [round(float(b), 6) for b in beta_c]
        counts = pd.Series(row_cap[row_cap >= 0]).value_counts()
        payload["captains"] = {n: [round(float(v), 5) for v in gamma[i]] for i, n in enumerate(names) if counts.get(i, 0) > 0}
    return payload


class LearnedAllocator:
    """Samples who bowls each over from the fitted conditional logit."""

    def __init__(self, pool: list, meta: dict, overs: int = 20, captain: str | None = None, quota: int = QUOTA,
                 plan: dict | None = None):
        model = meta.get("bowling_choice") or {}
        if not model:
            raise ValueError("metadata has no fitted bowling choice model; retrain the artifacts")
        self.pool = list(pool)
        self.overs = int(overs)
        self.quota = int(quota)
        self.plan = {int(k): v for k, v in (plan or {}).items() if v in self.pool}
        self.beta = np.array(model["beta"], dtype=float)
        self.usage = model.get("usage", {})
        self.styles = {**load_player_styles(), **meta.get("styles", {})}
        cols = [FEATURES.index(f) for f in model.get("captain_features", CAPTAIN_FEATURES)]
        gamma = model.get("captains", {}).get(captain) if captain else None
        if gamma is not None:
            self.beta = self.beta.copy()
            self.beta[cols] += np.array(gamma, dtype=float)

    def probabilities(self, over: int, used: dict, sequence: list, runs: dict, wkts: dict, openers: set, lefties: int) -> np.ndarray:
        prev = sequence[-1] if sequence else None
        two_ago = sequence[-2] if len(sequence) >= 2 else None
        phase = phase_of(over, self.overs)
        # features are on a 20-over scale; shorter matches map onto it
        scale = 20.0 / self.overs
        overs_left = max(1, int(round((self.overs - over) * scale)))
        # Keep the user's plan possible: a bowler planned for the next over rests
        # now, and overs planned later are held back from the quota.
        later = {}
        for k, b in self.plan.items():
            if k > over:
                later[b] = later.get(b, 0) + 1
        eligible = [b for b in self.pool if b != prev and used.get(b, 0) + later.get(b, 0) < self.quota
                    and self.plan.get(over + 1) != b]
        if not eligible:
            eligible = [b for b in self.pool if b != prev and used.get(b, 0) < self.quota]
        if not eligible:
            eligible = [b for b in self.pool if used.get(b, 0) < self.quota] or list(self.pool)
        rows = [features(b, used.get(b, 0), runs.get(b, 0), wkts.get(b, 0), phase, over, overs_left, b == two_ago,
                         spell_length(sequence, b), b in openers, self.usage.get(b), self.styles, lefties) for b in eligible]
        u = np.array(rows) @ self.beta
        p = np.exp(u - u.max())
        out = np.zeros(len(self.pool))
        for b, value in zip(eligible, p / p.sum()):
            out[self.pool.index(b)] = value
        return out

    def choose(self, over: int, used: dict, sequence: list, runs: dict | None = None, wkts: dict | None = None,
               openers: set | None = None, lefties: int = 0, planned: str | None = None, u: float | None = None) -> str:
        prev = sequence[-1] if sequence else None
        if planned and planned in self.pool and planned != prev and used.get(planned, 0) < self.quota:
            return planned
        p = self.probabilities(over, used, sequence, runs or {}, wkts or {}, openers or set(), lefties)
        if u is None:
            return self.pool[int(np.argmax(p))]
        return self.pool[min(len(self.pool) - 1, int(np.searchsorted(np.cumsum(p), u * p.sum())))]
