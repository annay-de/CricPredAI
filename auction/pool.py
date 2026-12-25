"""Player pools for the auction: who is in it, what they have done, what
they are worth to a team, and their base price.

    python -m auction.pool --pool next --workers 4
    python -m auction.pool --pool legends --workers 4

Writes artifacts/auction/pool_<pool>.json. Everything here is measured:

- role: batter, wicketkeeper, all-rounder, pace or spin, from balls faced and
  bowled in the IPL, bowling type and stumpings (see role_of);
- country: Data/player_nationality.csv (overseas = not India; blank = unknown);
- records: IPL career totals, by phase, and the latest season;
- value: wins added per match, simulated. The player goes into a standard XI
  of median players in place of a replacement-level player of the same role
  (20th percentile, at the player's own batting position). On the same random
  streams, we measure the runs that XI adds batting and saves bowling against
  the median XI, and turn runs into wins with the slope of winning on runs,
  fitted on simulated matches between median XIs. Runs are used rather than
  wins because they are far less noisy for the same number of simulations.
  It is a model estimate, not a market price;
- base price: a tier from the value rank (IPL base prices, 30 lakh to 2 crore).
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pandas as pd

from auction.models import MODEL_NAME, POOL_LABELS, ROOT, artifacts, conditions
from engine import Context, TeamPlan, lineups, player_style, simulate_innings_batch, simulate_match_batch

OUT = ROOT / "artifacts" / "auction"
DATA = ROOT / "Data"
ROLES = ["batter", "wicketkeeper", "all-rounder", "pace", "spin"]
ROLE_LABELS = {"batter": "Batter", "wicketkeeper": "Wicketkeeper", "all-rounder": "All-rounder",
               "pace": "Pace", "spin": "Spin"}
# IPL base prices in lakh, and the share of the pool in each tier from the top.
BASE_TIERS = [(200, 0.08), (150, 0.07), (125, 0.07), (100, 0.10), (75, 0.12), (50, 0.16), (40, 0.20), (30, 1.0)]
NEXT_SEASONS = 3  # the "next" pool is everyone who played in the last three seasons
# Legends: players who mattered in the IPL, about 300 of them. A long career
# or real output, or a standout recent season for newer players.
LEGEND_MATCHES, LEGEND_RUNS, LEGEND_WICKETS = 25, 600, 25
SPIN = {"off_spin", "wrist_spin", "left_spin"}
PACE = {"right_pace", "left_pace"}


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------

def load_ipl() -> pd.DataFrame:
    df = pd.read_csv(DATA / "ipl_cricsheet.csv", dtype=str, low_memory=False)
    for column in ["over", "runs_batter", "runs_total", "runs_bowler", "valid_ball", "innings"]:
        df[column] = pd.to_numeric(df[column], errors="coerce").fillna(0).astype(int)
    df["season"] = df["date"].str[:4].astype(int)
    df["phase"] = np.select([df["over"] < 6, df["over"] < 16], ["powerplay", "middle"], "death")
    return df


BOWLER_WICKETS = {"caught", "bowled", "lbw", "stumped", "caught and bowled", "hit wicket"}


def _bat(frame: pd.DataFrame) -> pd.DataFrame:
    faced = frame[frame["extra_type"].fillna("") != "wides"]
    g = faced.groupby("batter")
    out = pd.DataFrame({
        "runs": g["runs_batter"].sum(),
        "balls": g.size(),
        "fours": g["runs_batter"].apply(lambda s: int((s == 4).sum())),
        "sixes": g["runs_batter"].apply(lambda s: int((s == 6).sum())),
    })
    dismissed = frame[frame["player_out"].notna() & ~frame["wicket_kind"].isin(["retired hurt"])]
    out["outs"] = dismissed.groupby("player_out").size().reindex(out.index).fillna(0).astype(int)
    innings = frame.groupby(["batter", "match_id"])["runs_batter"].sum()
    out["innings"] = innings.groupby(level=0).size()
    out["fifties"] = innings[innings >= 50].groupby(level=0).size().reindex(out.index).fillna(0).astype(int)
    return out


def _bowl(frame: pd.DataFrame) -> pd.DataFrame:
    g = frame.groupby("bowler")
    out = pd.DataFrame({
        "balls": g["valid_ball"].sum(),
        "runs": g["runs_bowler"].sum(),
        "wickets": frame[frame["wicket_kind"].isin(BOWLER_WICKETS)].groupby("bowler").size(),
        "innings": frame.groupby(["bowler", "match_id"]).size().groupby(level=0).size(),
    })
    return out.fillna(0).astype(int)


def records(df: pd.DataFrame) -> dict:
    bat, bowl = _bat(df), _bowl(df)
    bat_phase = {p: _bat(df[df["phase"] == p]) for p in ["powerplay", "middle", "death"]}
    bowl_phase = {p: _bowl(df[df["phase"] == p]) for p in ["powerplay", "middle", "death"]}
    latest = int(df["season"].max())
    last_bat, last_bowl = _bat(df[df["season"] == latest]), _bowl(df[df["season"] == latest])
    matches = pd.concat([
        df[["batter", "match_id"]].set_axis(["player", "match_id"], axis=1),
        df[["non_striker", "match_id"]].set_axis(["player", "match_id"], axis=1),
        df[["bowler", "match_id"]].set_axis(["player", "match_id"], axis=1),
    ]).drop_duplicates().groupby("player").size()
    teams = pd.concat([
        df[["batter", "batting_team"]].set_axis(["player", "team"], axis=1),
        df[["bowler", "bowling_team"]].set_axis(["player", "team"], axis=1),
    ]).drop_duplicates()
    seasons = pd.concat([
        df[["batter", "season"]].set_axis(["player", "season"], axis=1),
        df[["bowler", "season"]].set_axis(["player", "season"], axis=1),
    ]).drop_duplicates()
    fielding = df[df["wicket_kind"] == "stumped"]["fielders_involved"].dropna().str.strip("[]'\" ").value_counts()

    def bat_line(table, name):
        if name not in table.index:
            return None
        r = table.loc[name]
        return {"runs": int(r["runs"]), "balls": int(r["balls"]), "outs": int(r["outs"]),
                "fours": int(r["fours"]), "sixes": int(r["sixes"]), "innings": int(r["innings"]),
                "fifties": int(r["fifties"])}

    def bowl_line(table, name):
        if name not in table.index or int(table.loc[name, "balls"]) == 0:
            return None
        r = table.loc[name]
        return {"balls": int(r["balls"]), "runs": int(r["runs"]), "wickets": int(r["wickets"]),
                "innings": int(r["innings"])}

    out = {}
    names = set(matches.index)
    from data_pipeline import canonicalize_team
    for name in names:
        played = seasons[seasons["player"] == name]["season"]
        out[name] = {
            "matches": int(matches.get(name, 0)),
            "seasons": [int(played.min()), int(played.max())] if len(played) else None,
            "teams": sorted({canonicalize_team(t) for t in teams[teams["player"] == name]["team"]}),
            "bat": bat_line(bat, name),
            "bowl": bowl_line(bowl, name),
            "bat_phase": {p: bat_line(t, name) for p, t in bat_phase.items()},
            "bowl_phase": {p: bowl_line(t, name) for p, t in bowl_phase.items()},
            "latest": {"season": latest, "bat": bat_line(last_bat, name), "bowl": bowl_line(last_bowl, name)},
            "stumpings": int(fielding.get(name, 0)),
        }
    return out


# ---------------------------------------------------------------------------
# roles, nationality, ages
# ---------------------------------------------------------------------------

ALL_ROUNDER_SHARE = 0.2  # the smaller of batting and bowling, in balls, relative to the larger
ALL_ROUNDER_BALLS = 120


def role_of(name: str, meta: dict, stumpings: int) -> str:
    """Batter, wicketkeeper, all-rounder, pace or spin, from balls faced and
    bowled in the IPL: an all-rounder does neither less than a fifth as much
    as the other (and at least 120 balls of each); a batter who has made a
    stumping keeps wicket; bowlers split by bowling type."""
    record = meta.get("roles", {}).get(name, {})
    kind = player_style(name, meta)["kind"]
    bat, bowl = float(record.get("bat_balls", 0)), float(record.get("bowl_balls", 0))
    small, large = min(bat, bowl), max(bat, bowl)
    if large > 0 and small >= ALL_ROUNDER_BALLS and small / large >= ALL_ROUNDER_SHARE:
        return "all-rounder"
    if bat >= bowl:
        return "wicketkeeper" if stumpings >= 1 else "batter"
    if kind in SPIN:
        return "spin"
    return "pace"


def nationality() -> dict:
    path = DATA / "player_nationality.csv"
    frame = pd.read_csv(path, dtype=str).fillna("")
    return dict(zip(frame["name"], frame["country"]))


def ages(on: date) -> dict:
    frame = pd.read_csv(DATA / "player_dob.csv", dtype=str).dropna(subset=["dob"])
    born = pd.to_datetime(frame["dob"], errors="coerce")
    years = ((pd.Timestamp(on) - born).dt.days / 365.25).round(1)
    return {n: float(a) for n, a in zip(frame["name"], years) if pd.notna(a)}


# ---------------------------------------------------------------------------
# value
# ---------------------------------------------------------------------------

SLOTS = ["top", "top", "top", "middle", "middle", "wicketkeeper", "all-rounder", "pace", "spin", "pace", "spin"]
BOWLING_SLOTS = [6, 7, 8, 9, 10]
SLOT_FOR_ROLE = {"wicketkeeper": 5, "all-rounder": 6, "pace": 7, "spin": 8}


def preferred_position(name: str, meta: dict) -> float:
    return float(meta.get("roles", {}).get(name, {}).get("batting_position", {}).get("preferred", 6.0) or 6.0)


def _quality(name: str, meta: dict, role: str) -> float:
    record = meta.get("roles", {}).get(name, {})
    if role in {"pace", "spin"}:
        return float(record.get("bowling_score", 0.0))
    if role == "all-rounder":
        return float(record.get("batting_score", 0.0)) + float(record.get("bowling_score", 0.0))
    return float(record.get("batting_score", 0.0))


def reference_players(players: list[str], roles: dict, meta: dict) -> dict:
    """Median and replacement-level (20th percentile) regulars of each slot
    kind, among players with a real sample."""
    record = meta.get("roles", {})
    groups = {"top": [], "middle": [], "wicketkeeper": [], "all-rounder": [], "pace": [], "spin": []}
    for p in players:
        r = record.get(p, {})
        role = roles[p]
        if role == "batter" and r.get("effective_bat_balls", 0) >= 150:
            groups["top" if preferred_position(p, meta) <= 3.5 else "middle"].append(p)
        elif role == "wicketkeeper" and r.get("effective_bat_balls", 0) >= 100:
            groups["wicketkeeper"].append(p)
        elif role == "all-rounder" and r.get("effective_bat_balls", 0) >= 60 and r.get("effective_bowl_balls", 0) >= 60:
            groups["all-rounder"].append(p)
        elif role in {"pace", "spin"} and r.get("effective_bowl_balls", 0) >= 150:
            groups[role].append(p)
    out = {}
    for kind, members in groups.items():
        role = kind if kind not in {"top", "middle"} else "batter"
        ranked = sorted(members, key=lambda p: _quality(p, meta, role))
        if not ranked:
            raise ValueError(f"no regular {kind} players to build the reference XI")
        pick = lambda q, k=0: ranked[min(len(ranked) - 1, max(0, int(round(q * (len(ranked) - 1))) + k))]
        out[kind] = {"median": [pick(0.5, k) for k in range(3)], "replacement": pick(0.2)}
    return out


def median_xi(ref: dict) -> list[str]:
    taken: list[str] = []
    for kind in SLOTS:
        options = [p for p in ref[kind]["median"] if p not in taken]
        taken.append(options[0])
    return taken


def _slot_for(name: str, role: str, meta: dict) -> int:
    if role in SLOT_FOR_ROLE:
        return SLOT_FOR_ROLE[role]
    position = preferred_position(name, meta)
    return min(2, max(0, int(round(position)) - 1)) if position <= 3.5 else (3 if position < 4.5 else 4)


def with_player(xi: list[str], slot: int, name: str, meta: dict) -> tuple[list[str], list[str]]:
    """Put `name` in place of the player in `slot`, at their own batting position."""
    if name in xi:
        slot = xi.index(name)
    removed = xi[slot]
    bowlers = [xi[i] for i in BOWLING_SLOTS]
    rest = [p for p in xi if p != removed]
    position = int(np.clip(round(preferred_position(name, meta)), 1, len(rest) + 1))
    order = rest[: position - 1] + [name] + rest[position - 1:]
    if removed in bowlers:
        bowlers = [name if p == removed else p for p in bowlers]
    return order, bowlers


_WORKER: dict = {}


def _init(pool: str, sims: int):
    import os
    os.cpu_count = lambda: 1  # one model thread per worker process
    meta, models = artifacts(pool)
    _WORKER.update(pool=pool, meta=meta, models=models, sims=sims)


def _innings_runs(kind: str, order: list[str], bowlers: list[str], base: list[str], base_bowlers: list[str]) -> float:
    """Mean first-innings runs: scored by the test XI ("bat") or conceded by
    it ("bowl") against the median XI, on fixed random streams."""
    pool, meta, models, sims = _WORKER["pool"], _WORKER["meta"], _WORKER["models"], _WORKER["sims"]
    test_bat, test_bowl = lineups(TeamPlan("A", list(order), list(bowlers)), True, False)
    base_bat, base_bowl = lineups(TeamPlan("B", list(base), list(base_bowlers)), True, False)
    ctx = Context(models, meta, MODEL_NAME, conditions(pool, "Unknown", "A", "bat", impact_rule=False))
    batting, bowling = (test_bat, base_bowl) if kind == "bat" else (base_bat, test_bowl)
    batch = simulate_innings_batch(ctx, seeds=np.arange(1, sims + 1), innings=1, batting=batting, bowling=bowling)
    return float(batch.runs.mean())


def _evaluate(job: tuple) -> tuple:
    key, kind, order, bowlers, base, base_bowlers = job
    return key, kind, _innings_runs(kind, order, bowlers, base, base_bowlers)


def wins_per_run(pool: str, base: list[str], base_bowlers: list[str], sims: int = 2000) -> float:
    """Average marginal effect of one first-innings run on winning, fitted on
    simulated matches between two median XIs."""
    from sklearn.linear_model import LogisticRegression
    meta, models = artifacts(pool)
    a, b = TeamPlan("A", list(base), list(base_bowlers)), TeamPlan("B", list(base), list(base_bowlers))
    cond = conditions(pool, "Unknown", "A", "bat", impact_rule=False)
    batch = simulate_match_batch(a, b, models, meta, MODEL_NAME, cond, np.arange(900_001, 900_001 + sims))
    winners = np.array(batch.winner)
    keep = winners != "Tie"
    x = batch.first.runs[keep].reshape(-1, 1).astype(float)
    y = (winners[keep] == "A").astype(int)
    fit = LogisticRegression(C=1e6).fit(x, y)
    p = fit.predict_proba(x)[:, 1]
    return float(np.mean(fit.coef_[0][0] * p * (1 - p)))


def relevant_legend(rec: dict, latest_season: int) -> bool:
    """Enough of an IPL career to belong in the Legends pool."""
    bat, bowl, last = rec.get("bat") or {}, rec.get("bowl") or {}, rec.get("latest") or {}
    if (rec.get("matches") or 0) >= LEGEND_MATCHES or bat.get("runs", 0) >= LEGEND_RUNS or bowl.get("wickets", 0) >= LEGEND_WICKETS:
        return True
    lb, lw = last.get("bat") or {}, last.get("bowl") or {}
    if (last.get("season") or 0) < latest_season - 1:
        return False
    runs, balls = lb.get("runs", 0), lb.get("balls", 0)
    return runs >= 300 or (runs >= 150 and balls and 100 * runs / balls >= 150) or lw.get("wickets", 0) >= 12


def stature(rec: dict) -> float:
    """Career standing for Legends base prices: runs, wickets and matches."""
    bat, bowl = rec.get("bat") or {}, rec.get("bowl") or {}
    return bat.get("runs", 0) + 22 * bowl.get("wickets", 0) + 5 * (rec.get("matches") or 0)


def trim_legends(payload: dict) -> dict:
    """Apply the Legends rule to a built pool and price it by stature."""
    latest = payload["latest_season"]
    players = [p for p in payload["players"] if relevant_legend(p.get("records") or {}, latest)]
    players.sort(key=lambda p: stature(p.get("records") or {}), reverse=True)
    price_tiers(players)
    players.sort(key=lambda r: r["value"], reverse=True)
    return {**payload, "players": players}


def build(pool: str, sims: int, workers: int) -> dict:
    meta, _ = artifacts(pool)
    df = load_ipl()
    recs = records(df)
    latest = int(df["season"].max())
    if pool == "next":
        recent = df[df["season"] > latest - NEXT_SEASONS]
        members = sorted(set(recent["batter"]) | set(recent["bowler"]))
    else:
        members = sorted(set(df["batter"]) | set(df["bowler"]))
        members = [p for p in members if p in recs and relevant_legend(recs[p], latest)]
    members = [p for p in members if p in meta.get("roles", {}) and p in recs]
    roles = {p: role_of(p, meta, recs[p]["stumpings"]) for p in members}
    ref = reference_players(members, roles, meta)
    base_xi = median_xi(ref)
    base_bowlers = [base_xi[i] for i in BOWLING_SLOTS]

    slot_of = {p: _slot_for(p, roles[p], meta) for p in members}
    jobs = []
    for slot in range(len(SLOTS)):
        order, bowlers = with_player(base_xi, slot, ref[SLOTS[slot]]["replacement"], meta)
        jobs.append((("ref", slot), "bat", order, bowlers, base_xi, base_bowlers))
        if slot in BOWLING_SLOTS:
            jobs.append((("ref", slot), "bowl", order, bowlers, base_xi, base_bowlers))
    for p in members:
        order, bowlers = with_player(base_xi, slot_of[p], p, meta)
        jobs.append((("player", p), "bat", order, bowlers, base_xi, base_bowlers))
        if base_xi.index(p) in BOWLING_SLOTS if p in base_xi else slot_of[p] in BOWLING_SLOTS:
            jobs.append((("player", p), "bowl", order, bowlers, base_xi, base_bowlers))

    started = time.time()
    slope = wins_per_run(pool, base_xi, base_bowlers)
    print(f"wins per run {slope:.4f} ({time.time() - started:.0f}s)", flush=True)
    results: dict = {}
    # Fresh worker processes: forking after the model libraries have started
    # their threads can deadlock.
    with get_context("spawn").Pool(workers, initializer=_init, initargs=(pool, sims)) as workers_pool:
        for i, (key, kind, runs) in enumerate(workers_pool.imap_unordered(_evaluate, jobs, chunksize=2)):
            results[(key, kind)] = runs
            if (i + 1) % 50 == 0:
                print(f"{i + 1}/{len(jobs)} in {time.time() - started:.0f}s", flush=True)

    def runs_added(p: str) -> tuple[float, float]:
        slot = base_xi.index(p) if p in base_xi else slot_of[p]
        bat = results[(("player", p), "bat")] - results[(("ref", slot), "bat")]
        bowl = 0.0
        if (("player", p), "bowl") in results:
            bowl = results[(("ref", slot), "bowl")] - results[(("player", p), "bowl")]
        return bat, bowl

    countries = nationality()
    age = ages(date(latest + 1, 3, 20))
    players = []
    for p in members:
        bat_runs, bowl_runs = runs_added(p)
        value = slope * (bat_runs + bowl_runs)
        style = player_style(p, meta)
        country = countries.get(p, "")
        players.append({
            "name": p,
            "role": roles[p],
            "hand": style["hand"],
            "bowling": style["kind"],
            "country": country,
            "overseas": None if not country else country != "India",
            "age": age.get(p),
            "value": round(float(value), 4),
            "runs_batting": round(float(bat_runs), 2),
            "runs_bowling": round(float(bowl_runs), 2),
            "records": recs[p],
        })
    if pool == "legends":
        players.sort(key=lambda r: stature(r["records"]), reverse=True)
        price_tiers(players)
    players.sort(key=lambda r: r["value"], reverse=True)
    if pool != "legends":
        price_tiers(players)
    return {
        "pool": pool,
        "label": POOL_LABELS[pool],
        "built": date.today().isoformat(),
        "model": MODEL_NAME,
        "profile": meta.get("profile"),
        "innings_per_player": sims,
        "wins_per_run": round(slope, 5),
        "latest_season": latest,
        "reference_xi": base_xi,
        "replacement": {kind: ref[kind]["replacement"] for kind in ref},
        "players": players,
    }


def price_tiers(players: list[dict]) -> None:
    """Base price from the value rank (players sorted by value, best first)."""
    n = len(players)
    edge, tiers = 0.0, []
    for price, share in BASE_TIERS:
        edge = min(1.0, edge + share)
        tiers.append((price, edge))
    for i, player in enumerate(players):
        rank = (i + 0.5) / n
        player["base"] = next(price for price, edge in tiers if rank <= edge)


def build_context() -> dict:
    """Facts the game server needs at run time, so it never reads the raw
    ball-by-ball file (which is not in the repository): grounds with at
    least three IPL matches, the latest season's most common toss call, and
    every player's most recent IPL team."""
    from data_pipeline import canonicalize_team, canonicalize_venue

    df = load_ipl()
    matches = df.drop_duplicates("match_id")
    venues = matches["venue"].map(canonicalize_venue).value_counts()
    grounds = {}
    for pool, profile in [("next", "modern"), ("legends", "lifetime")]:
        meta, _ = artifacts(pool)
        grounds[pool] = sorted(v for v in meta.get("venues", []) if venues.get(v, 0) >= 3)
    latest = matches[matches["season"] == matches["season"].max()]
    toss = latest["toss_decision"].value_counts().idxmax()
    rows = pd.concat([df[["date", "batter", "batting_team"]].set_axis(["date", "player", "team"], axis=1),
                      df[["date", "bowler", "bowling_team"]].set_axis(["date", "player", "team"], axis=1)])
    last = rows.sort_values("date", kind="stable").groupby("player").tail(1)
    return {
        "grounds": grounds,
        "ground_matches": {v: int(n) for v, n in venues.items()},
        "toss_default": "bat" if toss == "bat" else "field",
        "toss_season": int(latest["season"].iloc[0]),
        "last_team": {p: canonicalize_team(t) for p, t in zip(last["player"], last["team"])},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pool", choices=sorted(POOL_LABELS) + ["context"], required=True,
                        help="a player pool, or 'context' for the server's ground, toss and last-team facts")
    parser.add_argument("--sims", type=int, default=600, help="simulated innings per player and side")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--trim", action="store_true", help="re-apply the Legends rule to the built pool (no simulation)")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.pool == "context":
        path = OUT / "context.json"
        path.write_text(json.dumps(build_context(), indent=1, sort_keys=True), encoding="utf-8")
        print(path)
        return
    if args.trim and args.pool == "legends":
        path = OUT / "pool_legends.json"
        payload = trim_legends(json.loads(path.read_text(encoding="utf-8")))
        path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        print(path, len(payload["players"]), "players")
        return
    payload = build(args.pool, args.sims, args.workers)
    path = OUT / f"pool_{args.pool}.json"
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    print(path, len(payload["players"]), "players")


if __name__ == "__main__":
    main()
