"""AI managers: same rules and information as a person, plus simulated value.

Each AI bids up to  fair price x need x purse pressure, where
- fair price shares out the money in the room by simulated value above
  replacement level, over the players the room needs (the base price is the
  floor);
- need rises when a role is short of the target squad shape and falls once it
  is covered;
- purse pressure falls as money runs short of what the remaining slots need.

Difficulty: casual bids on base price and role with large mistakes; standard
follows value and need; sharp also looks ahead at who is still to come.
"""
from __future__ import annotations

import random
from typing import Optional

SHAPE = {"batter": 6, "wicketkeeper": 2, "all-rounder": 4, "pace": 6, "spin": 4}
NOISE = {"casual": 0.35, "standard": 0.10, "sharp": 0.04}


def fair_prices(players: list[dict], franchises: int, purse: int, squad_target: int) -> dict:
    """Fair price in lakh for every player in the pool."""
    ranked = sorted(players, key=lambda p: p["value"], reverse=True)
    needed = ranked[: max(1, franchises * squad_target)]
    floor = needed[-1]["value"]
    spare = max(0, franchises * purse - sum(p["base"] for p in needed))
    excess = {p["name"]: max(0.0, p["value"] - floor) for p in players}
    total = sum(excess[p["name"]] for p in needed) or 1.0
    return {p["name"]: int(p["base"] + spare * excess[p["name"]] / total) for p in players}


def target_shape(squad_min: int, squad_max: int) -> dict:
    size = min(squad_max, max(squad_min, 22))
    scale = size / sum(SHAPE.values())
    return {role: max(1, round(n * scale)) for role, n in SHAPE.items()}


def need(role: str, counts: dict, shape: dict) -> float:
    have, want = counts.get(role, 0), shape.get(role, 1)
    if have < want / 2:
        return 1.3
    if have < want:
        return 1.0
    if have < want + 2:
        return 0.55
    return 0.2


def ceiling(ai: dict, player: dict, *, fair: dict, settings, squad: dict, remaining: list[dict],
            cheapest: int, rng: random.Random) -> int:
    """The most this AI will pay for `player`, in lakh."""
    level = ai.get("level", "standard")
    counts: dict = {}
    for name in squad["players"]:
        counts[squad["roles"][name]] = counts.get(squad["roles"][name], 0) + 1
    shape = target_shape(settings.squad_min, settings.squad_max)
    if player.get("overseas") and squad["overseas"] >= settings.overseas_max:
        return 0
    if len(squad["players"]) >= settings.squad_max:
        return 0
    slots_to_target = max(1, sum(shape.values()) - len(squad["players"]))
    if level == "casual":
        price = player["base"] * (1.0 + 3.0 * rng.random()) * need(player["role"], counts, shape)
    else:
        price = fair.get(player["name"], player["base"]) * need(player["role"], counts, shape)
        upcoming = [p for p in remaining if p["name"] != player["name"]]
        average = sum(fair.get(p["name"], p["base"]) for p in upcoming[:slots_to_target * 4]) / max(1, min(len(upcoming), slots_to_target * 4))
        pressure = (squad["purse"] / slots_to_target) / max(1.0, average)
        price *= min(1.4, max(0.5, pressure))
        if level == "sharp":
            same = [p for p in upcoming if p["role"] == player["role"] and p["value"] > player["value"]]
            price *= 0.88 if len(same) >= 4 else 1.12 if len(same) <= 1 else 1.0
    price *= 1.0 + rng.uniform(-NOISE[level], NOISE[level])
    reserve = max(0, settings.squad_min - len(squad["players"]) - 1) * cheapest
    return int(max(0, min(price, squad["purse"] - reserve)))


def wants(ai: dict, player: dict, current: Optional[int], next_amount: int, leader: Optional[str], **kwargs) -> bool:
    if leader == ai["id"]:
        return False
    return next_amount <= ceiling(ai, player, **kwargs)


def delay(ai: dict, rng: random.Random, against_ai: bool = False) -> float:
    """Seconds an AI waits before bidding. Against a person it pauses like a
    person would; between AI managers it moves quickly."""
    if against_ai:
        return 0.35 + rng.random() * 0.45
    return {"casual": 0.5, "standard": 0.8, "sharp": 1.2}.get(ai.get("level"), 0.8) + rng.random() * 1.2


def nominate(ai: dict, available: list[dict], fair: dict, count: int) -> list[str]:
    """Accelerated round: the best-value players left in the roles it needs."""
    ranked = sorted(available, key=lambda p: fair.get(p["name"], p["base"]) - p["base"], reverse=True)
    return [p["name"] for p in ranked[:count]]
