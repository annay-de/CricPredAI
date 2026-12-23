"""The 2027 mini auction pool: the official list in the official order, the
players each team kept going in, and each team's purse.

    python -m auction.pool_2027 --workers 4

Reads Data/ipl2027_auction_list.csv, Data/ipl2027_retained.csv and
Data/ipl2027_purses.csv (built by auction/tools/ipl2027_data.py from the
iplt20players.com auction dataset, CC BY 4.0) and writes
artifacts/auction/pool_mini2027.json.

Players already in the "next" pool keep its records and simulated value.
Other players the model knows are valued the same way, on the same scale:
the same median XI, the same replacement players by slot, the same slope
from runs to wins and the same number of simulated innings. Players the
model does not know (mostly uncapped) are at replacement level, with no
records: in a match they play as a typical player of the league.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date
from multiprocessing import get_context

import pandas as pd

from auction.models import POOL_LABELS, artifacts
from auction.pool import (
    BOWLING_SLOTS, DATA, OUT, SLOTS, _evaluate, _init, _slot_for, ages, load_ipl, records, role_of, with_player,
)
from engine import player_style

SET_NAMES = {"BA": "batters", "WK": "wicketkeepers", "AL": "all-rounders", "FA": "fast bowlers", "SP": "spinners"}
ROLE_OF_SET = {"BA": "batter", "WK": "wicketkeeper", "AL": "all-rounder", "FA": "pace", "SP": "spin"}
SPIN = {"off_spin", "wrist_spin", "left_spin"}


def set_label(code: str) -> str:
    """'UFA3' -> 'Uncapped fast bowlers 3', 'BA1' -> 'Capped batters 1'."""
    uncapped = code.startswith("U")
    stem = code[1:] if uncapped else code
    letters = "".join(ch for ch in stem if ch.isalpha())
    number = "".join(ch for ch in stem if ch.isdigit())
    return f"{'Uncapped' if uncapped else 'Capped'} {SET_NAMES.get(letters, letters)} {number}".strip()


def role_from(text: str, name: str, meta: dict) -> str:
    text = (text or "").lower()
    if text in ROLE_OF_SET.values():
        return text
    if "keeper" in text:
        return "wicketkeeper"
    if "all" in text:
        return "all-rounder"
    if "bowl" in text:
        return "spin" if player_style(name, meta)["kind"] in SPIN else "pace"
    return "batter"


def values_for(names: list[str], base: dict, sims: int, workers: int) -> dict:
    """Wins added per match for players not in the "next" pool, valued
    exactly as auction/pool.py values its players."""
    meta, _ = artifacts("next")
    base_xi = base["reference_xi"]
    base_bowlers = [base_xi[i] for i in BOWLING_SLOTS]
    replacement = base["replacement"]
    roles = {p: role_of(p, meta, 0) for p in names}
    slot_of = {p: _slot_for(p, roles[p], meta) for p in names}
    jobs = []
    for slot in range(len(SLOTS)):
        order, bowlers = with_player(base_xi, slot, replacement[SLOTS[slot]], meta)
        jobs.append((("ref", slot), "bat", order, bowlers, base_xi, base_bowlers))
        if slot in BOWLING_SLOTS:
            jobs.append((("ref", slot), "bowl", order, bowlers, base_xi, base_bowlers))
    for p in names:
        order, bowlers = with_player(base_xi, slot_of[p], p, meta)
        jobs.append((("player", p), "bat", order, bowlers, base_xi, base_bowlers))
        if slot_of[p] in BOWLING_SLOTS:
            jobs.append((("player", p), "bowl", order, bowlers, base_xi, base_bowlers))
    results, started = {}, time.time()
    with get_context("spawn").Pool(workers, initializer=_init, initargs=("next", sims)) as pool:
        for i, (key, kind, runs) in enumerate(pool.imap_unordered(_evaluate, jobs, chunksize=2)):
            results[(key, kind)] = runs
            if (i + 1) % 25 == 0:
                print(f"{i + 1}/{len(jobs)} in {time.time() - started:.0f}s", flush=True)
    out = {}
    for p in names:
        slot = slot_of[p]
        bat = results[(("player", p), "bat")] - results[(("ref", slot), "bat")]
        bowl = results[(("ref", slot), "bowl")] - results[(("player", p), "bowl")] if (("player", p), "bowl") in results else 0.0
        out[p] = (round(base["wins_per_run"] * (bat + bowl), 4), round(bat, 2), round(bowl, 2))
    return out


def build(workers: int) -> dict:
    meta, _ = artifacts("next")
    known = set(meta.get("roles", {}))
    base = json.loads((OUT / "pool_next.json").read_text(encoding="utf-8"))
    by_name = {p["name"]: p for p in base["players"]}
    listed = pd.read_csv(DATA / "ipl2027_auction_list.csv", dtype=str, keep_default_na=False)
    kept = pd.read_csv(DATA / "ipl2027_retained.csv", dtype=str, keep_default_na=False)
    purses = pd.read_csv(DATA / "ipl2027_purses.csv")
    df = load_ipl()
    recs = records(df)
    age = ages(date(2027, 3, 20))

    rows = [("list", r) for _, r in listed.iterrows()] + [("kept", r) for _, r in kept.iterrows()]
    names = []
    for _, r in rows:
        n = r["model_name"] or r["name"]
        if n and n not in names:
            names.append(n)
    to_value = [n for n in names if n not in by_name and n in known]
    print(f"{len(names)} players, {len(to_value)} to value", flush=True)
    valued = values_for(to_value, base, int(base["innings_per_player"]), workers) if to_value else {}

    players, seen = [], set()
    for source, r in rows:
        n = r["model_name"] or r["name"]
        if n in seen:
            continue
        seen.add(n)
        overseas = r["overseas"] == "yes"
        if n in by_name:
            entry = dict(by_name[n])
        else:
            style = player_style(n, meta) if n in known else {"hand": "unknown", "kind": "unknown"}
            value, bat, bowl = valued.get(n, (0.0, 0.0, 0.0))
            code = "".join(ch for ch in str(r.get("set", "")) if ch.isalpha()).lstrip("U") if source == "list" else ""
            role = ROLE_OF_SET.get(code) or role_from(r.get("role", ""), n, meta)
            entry = {"name": n, "role": role, "hand": style["hand"], "bowling": style["kind"], "age": age.get(n),
                     "value": value, "runs_batting": bat, "runs_bowling": bowl, "records": recs.get(n, {})}
            if n not in known:
                entry["new"] = True  # no T20 record in the model's data
        entry["official_name"] = r["name"]
        entry["country"] = r["origin"] if source == "list" and overseas else ("India" if not overseas else entry.get("country") or "")
        entry["overseas"] = overseas
        if source == "list":
            entry["base"] = int(r["base_lakh"])
            entry["list_no"] = int(r["no"])
            entry["set_code"] = r["set"]
            entry["set"] = set_label(r["set"])
        else:
            entry["base"] = 30
            entry["retained_by"] = r["team"]
            entry["retained_price"] = int(r["price_lakh"])
        players.append(entry)

    retained = {}
    for _, r in kept.iterrows():
        retained.setdefault(r["team"], []).append({"name": r["model_name"] or r["name"], "price": int(r["price_lakh"])})
    return {
        "pool": "mini2027",
        "label": POOL_LABELS["mini2027"],
        "built": date.today().isoformat(),
        "model": base["model"], "profile": base["profile"],
        "innings_per_player": base["innings_per_player"], "wins_per_run": base["wins_per_run"],
        "latest_season": base["latest_season"], "reference_xi": base["reference_xi"], "replacement": base["replacement"],
        "official": True,
        "source": "iplt20players.com IPL auction dataset (CC BY 4.0), https://iplt20players.com/data",
        "retained": retained,
        "purses": {r["team"]: int(r["purse_lakh"]) for _, r in purses.iterrows()},
        "players": players,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    payload = build(args.workers)
    path = OUT / "pool_mini2027.json"
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    listed = sum(1 for p in payload["players"] if "list_no" in p)
    print(path, len(payload["players"]), "players,", listed, "on the list")


if __name__ == "__main__":
    main()
