"""One league match: a single seeded simulation by the tested engine.

`play` follows engine.simulate_match_batch for one simulation (a test checks
the two agree ball for ball) and adds one thing: per-innings overrides of the
batting order and the over-by-over bowling plan. Each simulation draws its
random numbers in a fixed order, so re-running a match with the overs already
bowled pinned to the same bowlers and the batters already in kept in place
reproduces everything so far exactly; only what follows the new decisions can
change. That is how a managed match takes decisions between overs.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

import numpy as np

from auction.models import MODEL_NAME, artifacts, conditions
from engine import (
    Context,
    Side,
    TeamPlan,
    _super_over_side,
    innings_result,
    lineups,
    simulate_innings_batch,
)

WICKET_COST_DEFAULT = 7.0


def wicket_cost(pool: str) -> float:
    meta, _ = artifacts(pool)
    return float((meta.get("legends") or {}).get("wicket_cost_runs", WICKET_COST_DEFAULT))


def team_plan(key: str, lineup: dict) -> TeamPlan:
    impact = lineup.get("impact") or {}
    return TeamPlan(
        name=key,
        xi=list(lineup["xi"]),
        bowlers=list(lineup["bowlers"]),
        impact_in=impact.get("in"),
        impact_out=impact.get("out"),
        impact_when="break",
        captain=lineup.get("captain"),
    )


def _apply(side: Side, override: Optional[dict]) -> Side:
    if not override:
        return side
    order = list(side.order)
    if override.get("order"):
        wanted = [p for p in override["order"] if p in order]
        if sorted(wanted) == sorted(order):
            order = wanted
    plan = dict(side.plan)
    for over, bowler in (override.get("plan") or {}).items():
        if bowler in side.pool:
            plan[int(over)] = bowler
    return replace(side, order=order, plan=plan)


def sides(home: TeamPlan, away: TeamPlan, toss_winner: str, decision: str, impact_rule: bool):
    if decision == "bat":
        first = home if toss_winner == home.name else away
    else:
        first = away if toss_winner == home.name else home
    second = away if first is home else home
    first_bat, first_bowl = lineups(first, True, impact_rule)
    second_bat, second_bowl = lineups(second, False, impact_rule)
    return first, second, first_bat, first_bowl, second_bat, second_bowl


def play(home: TeamPlan, away: TeamPlan, *, pool: str, venue: str, seed: int, toss_winner: str,
         decision: str, impact_rule: bool = True, overrides: Optional[dict] = None) -> dict:
    """Simulate one match in full. `overrides` maps innings (1 or 2) to
    {"bat": {"order": [...]}, "bowl": {"plan": {over: bowler}}}. Managed mode
    re-runs the whole match after each decision and reveals only the overs
    played so far; the replay guarantee keeps those overs unchanged."""
    meta, models = artifacts(pool)
    overrides = overrides or {}
    cond = conditions(pool, venue, toss_winner, decision, impact_rule)
    ctx = Context(models, meta, MODEL_NAME, cond)
    first, second, first_bat, first_bowl, second_bat, second_bowl = sides(home, away, toss_winner, decision, impact_rule)
    seeds = np.array([int(seed)], dtype=np.int64)
    one = _apply(first_bat, overrides.get(1, {}).get("bat"))
    one_bowl = _apply(second_bowl, overrides.get(1, {}).get("bowl"))
    inn1 = simulate_innings_batch(ctx, seeds=seeds, innings=1, batting=one, bowling=one_bowl, overs=20, record=True)
    target = np.array([int(inn1.runs[0]) + 1])
    two = _apply(second_bat, overrides.get(2, {}).get("bat"))
    two_bowl = _apply(first_bowl, overrides.get(2, {}).get("bowl"))
    inn2 = simulate_innings_batch(ctx, seeds=seeds, innings=2, batting=two, bowling=two_bowl, target=target,
                                  overs=20, record=True)

    runs1, runs2 = int(inn1.runs[0]), int(inn2.runs[0])
    if runs2 >= runs1 + 1:
        winner, margin = second.name, f"by {len(inn2.order) - 1 - int(inn2.wickets[0])} wickets"
    elif runs2 < runs1:
        winner, margin = first.name, f"by {runs1 - runs2} runs"
    else:
        winner, margin = "Tie", "scores level"
    super_overs = []
    if winner == "Tie":
        # As the engine: the chasing side bats first in a super over.
        for round_index in range(3):
            so1 = simulate_innings_batch(ctx, seeds=seeds, innings=1, batting=_super_over_side(second_bat, ctx, True),
                                         bowling=_super_over_side(first_bowl, ctx, False), overs=1, max_wickets=2,
                                         stream=10 + 2 * round_index)
            so2 = simulate_innings_batch(ctx, seeds=seeds, innings=2, batting=_super_over_side(first_bat, ctx, True),
                                         bowling=_super_over_side(second_bowl, ctx, False), target=so1.runs + 1,
                                         overs=1, max_wickets=2, stream=11 + 2 * round_index)
            a, b = int(so1.runs[0]), int(so2.runs[0])
            super_overs.append({second.name: a, first.name: b})
            if b > a:
                winner, margin = first.name, f"super over ({b}–{a})"
                break
            if b < a:
                winner, margin = second.name, f"super over ({a}–{b})"
                break
        else:
            winner, margin = "Tie", "tied after three super overs"
    return {
        "first": first.name,
        "second": second.name,
        "innings": [_innings(inn1, None), _innings(inn2, int(target[0]))],
        "winner": winner,
        "margin": margin,
        "super_overs": super_overs,
    }


def _innings(batch, target: Optional[int]) -> dict:
    data = innings_result(batch, 0, target, 20)
    balls = data["ball_by_ball"]
    rows = [] if balls.empty else balls[["ball", "over", "bowler", "batter", "outcome", "runs", "batter_runs",
                                         "extra_type", "wicket", "dismissal", "fielder", "score", "wickets"]]
    rows = [] if isinstance(rows, list) else rows.to_dict("records")
    overs = data["over_summary"].to_dict("records") if not data["over_summary"].empty else []
    return {
        "team": batch.team,
        "opponent": batch.opponent,
        "runs": data["runs"],
        "wickets": data["wickets"],
        "overs": data["overs"],
        "target": target,
        "end": data["end_reason"],
        "batting": data["batting_card"].to_dict("records"),
        "bowling": data["bowling_card"].to_dict("records"),
        "fow": data["fall_of_wickets"].to_dict("records"),
        "over_summary": overs,
        "balls": rows,
        "order": list(batch.order),
        "pool": list(batch.pool),
    }


def impact(result: dict, cost: float) -> dict:
    """Runs plus wickets at the measured cost of a wicket, per player."""
    totals: dict = {}
    for inn in result["innings"]:
        for row in inn.get("batting", []):
            totals[row["Batter"]] = totals.get(row["Batter"], 0.0) + float(row["R"])
        for row in inn.get("bowling", []):
            totals[row["Bowler"]] = totals.get(row["Bowler"], 0.0) + cost * float(row["W"])
    return totals


def win_curve(result: dict, pool: str) -> list:
    """Chance the side batting first wins after every ball, from the trained
    win-probability model (the Lab's worm uses the same model)."""
    import pandas as pd

    from auction.models import era

    _, models = artifacts(pool)
    model = models.get("win_probability")
    features = getattr(model, "feature_names_win_", None) if model is not None else None
    if features is None:
        return []
    settings = era(pool)
    target = int(result["innings"][0]["runs"]) + 1
    rows, labels = [], []
    for number, inn in enumerate(result["innings"], start=1):
        legal = 0
        for ball in inn["balls"]:
            if ball["extra_type"] not in {"wides", "noballs"}:
                legal += 1
            remaining = max(1, 120 - legal)
            runs = int(ball["score"])
            required = max(0, target - runs) if number == 2 else 0
            rows.append({
                "innings": number, "balls_bowled": legal, "balls_remaining": remaining, "team_runs": runs,
                "team_wicket": int(ball["wickets"]), "target": target if number == 2 else 0,
                "runs_required": required, "required_run_rate": 6.0 * required / remaining if number == 2 else 0.0,
                "current_run_rate": 6.0 * runs / max(1, legal), "impact_era": settings["impact_era"],
                "env_rpo": settings["env_rpo"],
            })
            labels.append((number, legal))
    if not rows:
        return []
    p = model.predict_proba(pd.DataFrame(rows)[features])[:, 1]
    curve = []
    for (number, legal), value in zip(labels, p):
        p_first = float(value if number == 1 else 1 - value)
        curve.append([number, legal, round(p_first, 3)])
    if result.get("winner") == result["second"]:
        curve[-1][2] = 0.0
    elif result.get("winner") == result["first"]:
        curve[-1][2] = 1.0
    return curve
