"""Lineups: the automatic pick and the checks every submitted lineup passes.

A lineup is {"xi": [11 names in batting order], "bowlers": [...],
"captain": name, "impact": {"in": name, "out": name} or None,
"toss": "bat" | "field"}.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from typing import Optional

import pandas as pd

from auction.models import ROOT, artifacts
from simulator import bowling_quota

BOWLING_ROLES = {"pace", "spin", "all-rounder"}
MIN_BOWLERS = -(-20 // bowling_quota(20))  # five bowlers to cover 20 overs
# The over-by-over allocation was learned from real innings, where the
# bowlers to choose between are the five to seven who bowled. Listing every
# all-rounder in the XI spreads the overs thinly, so lineups name at most
# seven and the automatic pick names six, as the Lab suggests.
MAX_BOWLERS = 7
AUTO_BOWLERS = 6


@lru_cache(maxsize=1)
def captaincy() -> Counter:
    path = ROOT / "Data" / "match_captains.csv"
    if not path.exists():
        return Counter()
    frame = pd.read_csv(path, dtype=str).dropna(subset=["captain"])
    return Counter(frame["captain"])


def toss_default() -> str:
    """The decision IPL captains made most often in the latest season."""
    from auction.room import context
    return context()["toss_default"]


def preferred(name: str, pool: str) -> float:
    meta, _ = artifacts(pool)
    return float(meta.get("roles", {}).get(name, {}).get("batting_position", {}).get("preferred", 7.0) or 7.0)


def bowls(player: dict) -> bool:
    record = (player.get("records") or {}).get("bowl") or {}
    return player["role"] in BOWLING_ROLES or record.get("balls", 0) >= 120


def overseas_count(names, players: dict) -> int:
    return sum(1 for n in names if players[n].get("overseas"))


def auto_lineup(squad: list[str], players: dict, pool: str, settings) -> Optional[dict]:
    """Best XI the squad allows by simulated value: a wicketkeeper if there is
    one, at least five bowlers, the overseas limit (Impact Player included),
    batting order by each player's usual position, and the Impact Player as the
    best player left out."""
    ranked = sorted(squad, key=lambda n: players[n]["value"], reverse=True)
    limit = settings.overseas_xi
    xi: list[str] = []

    def can_add(name: str) -> bool:
        return name not in xi and (not players[name].get("overseas") or overseas_count(xi, players) < limit)

    keepers = [n for n in ranked if players[n]["role"] == "wicketkeeper"]
    if keepers:
        for k in keepers:
            if can_add(k):
                xi.append(k)
                break
    bowlers_ranked = sorted([n for n in squad if bowls(players[n])],
                            key=lambda n: players[n].get("runs_bowling", 0) + players[n]["value"] * 50, reverse=True)
    for name in bowlers_ranked:
        if sum(1 for n in xi if bowls(players[n])) >= MIN_BOWLERS:
            break
        if can_add(name):
            xi.append(name)
    for name in ranked:
        if len(xi) >= 11:
            break
        if can_add(name):
            xi.append(name)
    if len(xi) < 11:
        return None
    xi.sort(key=lambda n: (preferred(n, pool), -players[n]["value"]))
    bowlers = [n for n in sorted(xi, key=lambda n: players[n].get("runs_bowling", 0), reverse=True) if bowls(players[n])][:AUTO_BOWLERS]
    if len(bowlers) < MIN_BOWLERS:
        extra = [n for n in sorted(xi, key=lambda n: -((players[n].get("records") or {}).get("bowl") or {}).get("balls", 0))
                 if n not in bowlers]
        bowlers += extra[: MIN_BOWLERS - len(bowlers)]
    captain = max(xi, key=lambda n: (captaincy().get(n, 0), players[n]["value"]))
    impact = None
    if settings.impact_player:
        bench = [n for n in ranked if n not in xi]
        for sub in bench:
            out = min((n for n in xi if n != captain and players[n]["role"] != "wicketkeeper"
                       and bowls(players[n]) != bowls(players[sub])),
                      key=lambda n: players[n]["value"], default=None)
            if out is None:
                continue
            trial = {"xi": xi, "bowlers": bowlers, "captain": captain, "impact": {"in": sub, "out": out}}
            if lineup_problem(trial, squad, players, settings) is None:
                impact = {"in": sub, "out": out}
                break
    return {"xi": xi, "bowlers": bowlers, "captain": captain, "impact": impact, "toss": toss_default()}


def lineup_problem(lineup: dict, squad: list[str], players: dict, settings) -> Optional[str]:
    xi = list(lineup.get("xi") or [])
    owned = set(squad)
    if len(xi) != 11 or len(set(xi)) != 11:
        return "pick eleven different players"
    if any(n not in owned for n in xi):
        return "the XI must come from your squad"
    bowlers = list(lineup.get("bowlers") or [])
    if len(set(bowlers)) < MIN_BOWLERS or any(n not in xi for n in bowlers):
        return f"pick at least {MIN_BOWLERS} bowlers from the XI"
    if len(set(bowlers)) > MAX_BOWLERS:
        return f"pick at most {MAX_BOWLERS} bowlers: sides rarely use more, and extra names spread the overs thinly"
    if lineup.get("captain") not in xi:
        return "the captain must be in the XI"
    limit = settings.overseas_xi
    if overseas_count(xi, players) > limit:
        return f"at most {limit} overseas players in the XI"
    impact = lineup.get("impact")
    if impact:
        sub, out = impact.get("in"), impact.get("out")
        if not settings.impact_player:
            return "the Impact Player rule is off"
        if sub not in owned or sub in xi:
            return "the Impact Player must be a squad player outside the XI"
        if out not in xi:
            return "the replaced player must be in the XI"
        after = [sub if n == out else n for n in xi]
        if overseas_count(after, players) > limit:
            return f"at most {limit} overseas players on the field with the Impact Player"
    if lineup.get("toss", "field") not in {"bat", "field"}:
        return "the toss call is bat or field"
    return None
