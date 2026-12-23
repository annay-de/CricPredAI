"""The Lab's JSON API: the same simulations, tables and charts as the
Streamlit Lab, built from lab_core, served to the web client.

Simulations and optimisation run as background jobs (POST, then poll), on a
small thread pool so a busy server stays responsive. Finished runs are kept
in memory (least recently used first out); each run also keeps the request
that made it, and the client can send that again to rebuild a run the
server has forgotten, since a seed gives the same matches every time."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response

from data_pipeline import OUTCOMES
from engine import optimise_team
from lab_core import (
    FAVOURITE_BUCKETS, GROUND_LEVELS, HAND_LABELS, KIND_LABELS, MAX_SIMULATIONS, MODEL_LABELS, PHASE_LABELS,
    PROFILE_LABELS, SHORT_NAMES, build_match, cached_all_seasons, cached_artifacts, cached_backtest,
    cached_evaluation, cached_evaluation_matches, cached_evaluation_players, cached_teams, captain_history,
    chart_layout, era_label, era_options, era_settings, execute, fan_figure, favourite_record, franchise_team,
    ground_label, ground_shift, lineup_summary, manhattan_figure, match_problems, matchup_distribution,
    model_choices, pct, probability_figure, profile_presets, recommended_bowlers, replay_match, style_of,
    summarise_outcomes, totals_figure, wilson_interval, win_curve, worm_figure,
)
from replay import build_payload, build_replay_html
from simulator import available_profiles
from theme import WEB_PALETTE as PALETTE
from web.blocks import caption, columns, figure, h4, metrics, section, table

router = APIRouter(prefix="/api/lab")

# Small hosts (Render's free 512 MB plan) set LAB_WORKERS=1 and a lower RUN_LIMIT.
POOL = ThreadPoolExecutor(max_workers=int(os.environ.get("LAB_WORKERS", "2")), thread_name_prefix="lab")
RUNS: OrderedDict[str, dict] = OrderedDict()
RUN_LIMIT = int(os.environ.get("RUN_LIMIT", "48"))
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()


def profiles() -> list[str]:
    return [p for p in available_profiles() if p in PROFILE_LABELS]


def check_profile(profile: str) -> str:
    if profile not in profiles():
        raise HTTPException(404, "unknown data profile")
    return profile


# ---------------------------------------------------------------------------
# what the Lab form needs
# ---------------------------------------------------------------------------

def default_venue(venues: list[str]) -> str:
    final_venue = cached_teams().get("final", {}).get("venue", "Wankhede Stadium")
    if final_venue in venues:
        return final_venue
    return "Wankhede Stadium" if "Wankhede Stadium" in venues else venues[0]


@router.get("/meta")
def meta_info(profile: str = "modern"):
    profile = check_profile(profile)
    meta, _, models = cached_artifacts(profile)
    players = meta.get("players", [])
    roles = meta.get("roles", {})
    venues = meta.get("venues", [])
    preset_a, preset_b = profile_presets(profile, players)
    teams = cached_teams()
    counts, latest = captain_history()
    franchises = []
    if profile == "modern":
        for name in teams.get("teams", {}):
            team = franchise_team(name, players)
            if team:
                captain = latest.get(name)
                franchises.append({**team, "short": SHORT_NAMES.get(name, name),
                                   "captain": captain if captain in team["xi"] else None})
    defaults = []
    for side, label, preset, franchise in (("a", "Bengaluru", preset_a, "Royal Challengers Bengaluru"),
                                          ("b", "Gujarat", preset_b, "Gujarat Titans")):
        team = franchise_team(franchise, players) if profile == "modern" else None
        if team:
            defaults.append(team)
        else:
            name = label if profile == "modern" else ("Legends XI" if side == "a" else "All-time XI")
            defaults.append({"name": name, "xi": preset, "bowlers": recommended_bowlers(preset, meta), "substitute": None})
    for team in defaults:
        if not team.get("bowlers"):
            team["bowlers"] = recommended_bowlers(team["xi"], meta)
    habits = sorted((meta.get("bowling_choice") or {}).get("captains", {}))
    tuned = float((meta.get("layer_strengths") or {}).get("venue", 0.25))
    ground_default = min(GROUND_LEVELS, key=lambda level: abs(level - min(tuned, GROUND_LEVELS[-1])))
    eras = []
    for value in era_options(meta):
        settings = era_settings(value, meta)
        eras.append({"value": value, "label": era_label(value, meta), "env_rpo": round(settings["env_rpo"], 4),
                     "legends": bool(settings["legends"]), "impact_era": int(settings["impact_era"])})
    batters = sorted(p for p, r in roles.items() if r.get("bat_balls", 0) >= 30)
    bowlers = sorted(p for p, r in roles.items() if r.get("bowl_balls", 0) >= 30)
    return {
        "profile": profile,
        "profiles": [{"value": p, "label": PROFILE_LABELS[p]} for p in profiles()],
        "models": [{"value": m, "label": MODEL_LABELS.get(m, m)} for m in model_choices(meta, models)],
        "venues": venues,
        "venue": default_venue(venues),
        "players": players,
        "bowling_roles": sorted(p for p, r in roles.items() if r.get("role") in {"bowler", "all-rounder"}),
        "season": teams.get("season", ""),
        "franchises": franchises,
        "defaults": defaults,
        "captains": {"counts": {k: int(v) for k, v in counts.items() if k in set(players)},
                     "latest": latest, "habits": habits},
        "eras": eras,
        "era": "legends" if profile == "lifetime" else "next",
        "ground_levels": [{"value": g, "label": ground_label(g)} for g in GROUND_LEVELS],
        "ground": ground_default,
        "max_simulations": MAX_SIMULATIONS,
        "batters": batters,
        "facts": facts(meta),
        "bowlers": bowlers,
    }


def facts(meta: dict) -> dict:
    """Numbers for the landing, all from the shipped data and evaluations."""
    out = {"deliveries": int(meta.get("n_rows", 0)), "matches": int(meta.get("n_matches", 0)),
           "span": f"{str(meta.get('data_start_date', ''))[:4]}–{str(meta.get('data_end_date', ''))[:4]}"}
    backtest = cached_backtest()
    if backtest is not None and not backtest.empty:
        out["favourites_won"] = round(float(backtest["fav_won"].mean()), 3)
        out["backtest_matches"] = int(len(backtest))
    evaluation = cached_evaluation()
    if evaluation:
        shipped = evaluation["match_level"].get("no_era_model") or {}
        if "coverage_80" in shipped:
            out["coverage_80"] = round(float(shipped["coverage_80"]), 3)
            out["holdout_season"] = evaluation.get("season")
        base = evaluation["match_level"].get("baselines") or {}
        if "batting_first_rate" in base:
            out["batting_first_rate"] = round(float(base["batting_first_rate"]), 3)
    return out


@router.post("/derive")
def derive(body: dict):
    """Everything on the form that depends on the picks: lineup notes,
    suggested bowlers, the ground note and what blocks a run."""
    profile = check_profile(str(body.get("profile", "modern")))
    meta, _, _ = cached_artifacts(profile)
    teams = body.get("teams") or []
    out = []
    for team in teams:
        xi = [p for p in team.get("xi") or [] if p]
        bowlers = [p for p in team.get("bowlers") or [] if p in xi]
        out.append({"summary": lineup_summary(xi, meta, bowlers), "recommended": recommended_bowlers(xi, meta)})
    overs = int(body.get("overs", 20))
    situation = body.get("situation")
    clean = [{"name": t.get("name"), "xi": [p for p in t.get("xi") or [] if p], "bowlers": t.get("bowlers") or []}
             for t in teams]
    venue = str(body.get("venue", ""))
    return {
        "teams": out,
        "problems": match_problems(clean, overs, situation),
        "ground_note": ground_shift(meta, venue, float(body.get("ground", 0.25))) if venue else "",
    }


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------

def start_job(kind: str, work) -> str:
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "kind": kind, "state": "queued", "progress": 0.0, "result": None, "error": None,
           "started": time.time()}
    with LOCK:
        JOBS[job_id] = job
        for old in [k for k, v in JOBS.items() if time.time() - v["started"] > 3600]:
            JOBS.pop(old, None)

    def run():
        job["state"] = "running"
        try:
            job["result"] = work(job)
            job["state"] = "done"
        except HTTPException as error:
            job["state"], job["error"] = "error", str(error.detail)
        except Exception as error:  # reported to the client, logged by the server
            job["state"], job["error"] = "error", f"{type(error).__name__}: {error}"
        job["progress"] = 1.0

    POOL.submit(run)
    return job_id


@router.get("/jobs/{job_id}")
def job_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "no such job")
    return {k: job[k] for k in ("id", "kind", "state", "progress", "result", "error")}


# ---------------------------------------------------------------------------
# building and running a match
# ---------------------------------------------------------------------------

def clean_request(body: dict) -> dict:
    """Validate a Lab request and put it in canonical form."""
    profile = check_profile(str(body.get("profile", "modern")))
    meta, _, models = cached_artifacts(profile)
    players = set(meta.get("players", []))
    roles = meta.get("roles", {})
    overs = int(body.get("overs", 20))
    if not 5 <= overs <= 20:
        raise HTTPException(400, "overs must be 5 to 20")
    teams = []
    for raw in (body.get("teams") or [])[:2]:
        xi = [str(p) for p in raw.get("xi") or [] if p]
        unknown = [p for p in xi if p not in players]
        if unknown:
            raise HTTPException(400, f"not in this data: {', '.join(unknown[:3])}")
        impact = raw.get("impact") or {}
        sub = impact.get("in")
        if sub and sub not in players:
            raise HTTPException(400, f"not in this data: {sub}")
        plan = {}
        for key, bowler in (raw.get("plan") or {}).items():
            if bowler and bowler != "Auto" and 0 <= int(key) < overs:
                plan[str(int(key))] = str(bowler)
        teams.append({
            "name": str(raw.get("name") or "").strip()[:40] or f"Team {'AB'[len(teams)]}",
            "xi": xi,
            "bowlers": [str(p) for p in raw.get("bowlers") or [] if p in xi],
            "captain": raw.get("captain") if raw.get("captain") in xi else None,
            "impact": ({"in": sub, "out": impact.get("out") if impact.get("out") in xi else (xi[-1] if xi else None),
                        "bat_at": int(impact["bat_at"]) if impact.get("bat_at") else None,
                        "when": "start" if impact.get("when") == "start" else "break",
                        "bowls": roles.get(sub, {}).get("role") in {"bowler", "all-rounder"}} if sub else {}),
            "plan": plan,
        })
    if len(teams) != 2:
        raise HTTPException(400, "two teams are needed")
    situation = body.get("situation")
    if situation:
        situation = {k: int(situation.get(k, 0)) for k in ("target", "runs", "wickets", "balls")}
        situation["balls"] = max(0, min(overs * 6 - 1, situation["balls"]))
        situation["wickets"] = max(0, min(9, situation["wickets"]))
    era_value = str(body.get("era", "next"))
    if era_value not in era_options(meta):
        raise HTTPException(400, "unknown era")
    model = str(body.get("model", "xgboost"))
    if model not in model_choices(meta, models):
        raise HTTPException(400, "unknown model")
    names = [t["name"] for t in teams]
    toss_winner = body.get("toss_winner") if body.get("toss_winner") in names else names[0]
    ground = float(body.get("ground", 0.25))
    if ground not in GROUND_LEVELS:
        ground = min(GROUND_LEVELS, key=lambda level: abs(level - ground))
    venue = str(body.get("venue", ""))
    if venue not in meta.get("venues", []):
        raise HTTPException(400, "unknown venue")
    impact_rule = bool(body.get("impact_rule", True))
    if not impact_rule:
        for team in teams:
            team["impact"] = {}
    return {
        "profile": profile, "model": model, "venue": venue, "teams": teams, "toss_winner": toss_winner,
        "toss_decision": "field" if body.get("toss_decision") == "field" else "bat",
        "simulations": max(50, min(MAX_SIMULATIONS, int(body.get("simulations", 200)))),
        "era": era_value, "overs": overs, "impact_rule": impact_rule,
        "super_over": bool(body.get("super_over", True)), "ground": ground, "situation": situation or None,
        "seed": max(0, min(99_999, int(body.get("seed", 17)))),
    }


def plans_for(req: dict):
    meta, _, models = cached_artifacts(req["profile"])
    problems = match_problems(req["teams"], req["overs"], req["situation"])
    if problems:
        raise HTTPException(400, " ".join(problems))
    plans, conditions = build_match(
        req["teams"], venue=req["venue"], toss_winner=req["toss_winner"], toss_decision=req["toss_decision"],
        overs=req["overs"], impact_rule=req["impact_rule"], era=era_settings(req["era"], meta),
        super_over=req["super_over"], situation=req["situation"], ground=req["ground"],
    )
    return meta, models, plans, conditions


def run_id_for(req: dict) -> str:
    return hashlib.sha1(json.dumps(req, sort_keys=True).encode()).hexdigest()[:14]


def remember(run_id: str, run: dict) -> None:
    with LOCK:
        RUNS[run_id] = run
        RUNS.move_to_end(run_id)
        while len(RUNS) > RUN_LIMIT:
            RUNS.popitem(last=False)


def get_run(run_id: str) -> dict:
    with LOCK:
        run = RUNS.get(run_id)
        if run:
            RUNS.move_to_end(run_id)
    if not run:
        raise HTTPException(404, "this run is no longer on the server")
    return run


def simulate_now(req: dict) -> dict:
    run_id = run_id_for(req)
    with LOCK:
        known = RUNS.get(run_id)
    if known:
        return {"id": run_id}
    meta, models, plans, conditions = plans_for(req)
    run = execute(plans, models, meta, req["model"], conditions, req["simulations"], req["seed"], req["profile"])
    run["request"] = req
    run["replays"] = {run["shown_seed"]: run["result"]}
    remember(run_id, run)
    return {"id": run_id}


@router.post("/simulate")
def simulate(body: dict):
    req = clean_request(body)
    plans_for(req)  # report problems now, not from inside the job
    run_id = run_id_for(req)
    with LOCK:
        if run_id in RUNS:
            return {"id": run_id, "job": None}
    return {"id": run_id, "job": start_job("simulate", lambda job: simulate_now(req))}


@router.post("/optimise")
def optimise(body: dict):
    req = clean_request(body)
    side = 1 if body.get("side") == "b" else 0
    what = "bowlers" if body.get("what") == "bowlers" else "order"
    sims = int(body.get("sims", 60))
    if sims not in (60, 100, 160):
        sims = 60
    meta, models, plans, conditions = plans_for(req)
    expected = (8 if what == "order" else 12) * 3

    def work(job):
        outcome = optimise_team(plans, models, meta, req["model"], conditions, side, what, sims=sims,
                                progress=lambda k: job.__setitem__("progress", min(0.99, k / expected)))
        plan = outcome["plan"]
        return {
            "side": "b" if side else "a", "what": what, "name": plan.name,
            "xi": list(plan.xi), "bowlers": list(plan.bowlers),
            "summary": f"{plan.name} win {pct(outcome['start'], 1)} → {pct(outcome['final'], 1)}"
                       f" · {outcome['evaluations']} trials × {outcome['sims']} sims, confirmed on"
                       f" {outcome.get('confirm_sims', outcome['sims'])} fresh sims",
            "changes": [c["change"] for c in outcome["changes"]],
        }

    return {"job": start_job("optimise", work)}


# ---------------------------------------------------------------------------
# a run, laid out as the Results page
# ---------------------------------------------------------------------------

def replay_for(run: dict, seed: int) -> dict:
    replays = run.setdefault("replays", {})
    if seed not in replays:
        meta, _, models = cached_artifacts(run["profile"])
        replays[seed] = replay_match(run["plans"], models, meta, run["model"], run["conditions"], seed)
        while len(replays) > 12:
            replays.pop(next(iter(replays)))
    return replays[seed]


def sim_seed(run: dict, sim: int | None) -> tuple[int, int]:
    distribution = run["distribution"]
    if sim is None:
        seed = run["representative_seed"]
        sim = int(distribution.index[distribution["seed"] == seed][0]) + 1
    sim = max(1, min(len(distribution), int(sim)))
    return sim, int(distribution.iloc[sim - 1]["seed"])


def history_row(run: dict) -> dict:
    distribution = run["distribution"]
    conditions = run["conditions"]
    a, b = run["plans"]
    rates = distribution["winner"].value_counts(normalize=True)
    return {
        "Match": f"{a.name} v {b.name}",
        "Win A": pct(float(rates.get(a.name, 0.0)), 1),
        "Win B": pct(float(rates.get(b.name, 0.0)), 1),
        "Avg 1st": f"{distribution['first_runs'].mean():.0f}",
        "Avg 2nd": f"{distribution['second_runs'].mean():.0f}",
        "Era": f"{conditions.env_rpo:.1f} rpo",
        "Ground": ground_label(conditions.venue_strength) if conditions.venue_strength is not None else "0.25",
        "Overs": conditions.overs,
        "Impact": "on" if conditions.impact_rule else "off",
        "Sims": len(distribution),
        "Model": MODEL_LABELS.get(run["model"], run["model"]),
    }


def innings_blocks(innings: dict) -> list[dict]:
    if innings.get("batting_card") is None or innings["batting_card"].empty:
        return [{"type": "innings", "team": innings["team"], "score": str(innings["runs"])}]
    blocks = [
        {"type": "innings", "team": innings["team"],
         "score": f"{innings['runs']}/{innings['wickets']} ({innings['overs']} ov · {innings['end_reason']})"},
        h4("Batting"), table(innings["batting_card"]),
        h4("Bowling"), table(innings["bowling_card"]),
    ]
    if not innings["fall_of_wickets"].empty:
        blocks += [h4("Wickets"), table(innings["fall_of_wickets"])]
    return blocks


DELIVERY_COLUMNS = ["ball", "phase", "bowler", "batter", "outcome", "runs", "extras", "wicket", "dismissal",
                    "score", "wickets", "p_wicket", "p_boundary", "p_extra"]


def run_view(run_id: str, run: dict, sim: int | None) -> dict:
    distribution = run["distribution"]
    conditions = run["conditions"]
    meta, _, models = cached_artifacts(run["profile"])
    sims = len(distribution)
    chosen, seed = sim_seed(run, sim)
    _, typical = sim_seed(run, None)
    result = replay_for(run, seed)
    first_team = str(distribution["first_team"].iloc[0])
    second_team = str(distribution["second_team"].iloc[0])
    rates = distribution["winner"].value_counts(normalize=True)
    p_first = float(rates.get(first_team, 0.0))
    p_second = float(rates.get(second_team, 0.0))
    p_tie = max(0.0, 1.0 - p_first - p_second)
    favourite = first_team if p_first >= p_second else second_team
    record = favourite_record(max(p_first, p_second))
    interval = wilson_interval(int(round(max(p_first, p_second) * sims)), sims)

    scorecard = [figure(manhattan_figure(result))]
    for innings in (result["first"], result["second"]):
        scorecard += innings_blocks(innings)

    curve = win_curve(result, models, conditions)
    worm = [caption("No win-probability model.")] if curve is None else [
        figure(worm_figure(curve, result["first"]["team"], result["second"]["team"]))]

    outcome_table = distribution["winner"].value_counts().rename_axis("Outcome").reset_index(name="Simulations")
    outcome_table["Probability"] = (outcome_table["Simulations"] / sims).map(lambda v: f"{100 * v:.1f}%")
    outcome_table["95% interval"] = [
        (lambda i: f"{100 * i[0]:.0f}% – {100 * i[1]:.0f}%")(wilson_interval(int(c), sims))
        for c in outcome_table["Simulations"]
    ]
    quantiles = pd.DataFrame({
        "": ["10%", "25%", "Median", "75%", "90%"],
        first_team: np.percentile(distribution["first_runs"], [10, 25, 50, 75, 90]).round(0).astype(int),
        second_team: np.percentile(distribution["second_runs"], [10, 25, 50, 75, 90]).round(0).astype(int),
    })
    spread = [figure(probability_figure(distribution, first_team, second_team, gl=False)),
              figure(totals_figure(distribution, first_team, second_team)),
              table(outcome_table), table(quantiles)]

    projections = run["projections"]
    players = []
    batting = projections[projections["kind"] == "bat"].copy()
    bowling = projections[projections["kind"] == "bowl"].copy()
    if not batting.empty:
        batting = batting.sort_values(["Team", "Runs"], ascending=[True, False])
        players += [h4("Batting"), table(pd.DataFrame({
            "Team": batting["Team"], "Player": batting["Player"],
            "Bats": batting["Batted"].map(pct), "Runs": batting["Runs"].round(1),
            "Median": batting["Median"].round(0).astype(int), "SR": batting["SR"].round(0).astype(int),
            "30+": batting["30+"].map(pct), "50+": batting["50+"].map(pct),
        }))]
    if not bowling.empty:
        bowling = bowling.sort_values(["Team", "Wickets"], ascending=[True, False])
        players += [h4("Bowling"), table(pd.DataFrame({
            "Team": bowling["Team"], "Player": bowling["Player"],
            "Overs": bowling["Overs"].round(1), "Wickets": bowling["Wickets"].round(2),
            "Econ": bowling["Econ"].round(2), "2+": bowling["2+"].map(pct), "3+": bowling["3+"].map(pct),
        }))]

    deliveries = []
    for number, innings in enumerate((result["first"], result["second"]), start=1):
        balls = innings.get("ball_by_ball", pd.DataFrame())
        if balls is None or balls.empty:
            blocks = [caption("No deliveries.")]
        else:
            blocks = [table(balls[DELIVERY_COLUMNS]),
                      {"type": "download", "label": "Download CSV",
                       "href": f"/api/lab/runs/{run_id}/deliveries/{number}.csv?sim={chosen}"}]
        deliveries.append({"label": innings["team"], "blocks": blocks})
    delivery_blocks = [{"type": "switch", "options": deliveries},
                       {"type": "download", "label": "Download all simulations",
                        "href": f"/api/lab/runs/{run_id}/simulations.csv"}]

    return {
        "id": run_id,
        "request": run["request"],
        "history": history_row(run),
        "sims": sims,
        "sim": chosen,
        "typical": int(distribution.index[distribution["seed"] == typical][0]) + 1,
        "replay": None if conditions.situation else f"/api/lab/runs/{run_id}/replay/{chosen}",
        "verdict": {
            "sim": chosen, "winner": result["winner"], "verb": "win" if result["winner"] != "Tie" else "",
            "margin": result["margin"], "favourite": favourite, "p": round(100 * max(p_first, p_second), 1),
            "first": first_team, "second": second_team,
            "p_first": round(100 * p_first, 1), "p_second": round(100 * p_second, 1), "p_tie": round(100 * p_tie, 1),
        },
        "record": f"Favourites this strong won {pct(record[1])} of {record[0]} backtested matches" if record else "",
        "metrics": metrics([
            (f"{first_team} avg", f"{distribution['first_runs'].mean():.0f}"),
            (f"{second_team} avg", f"{distribution['second_runs'].mean():.0f}"),
            ("95% interval", f"{100 * interval[0]:.0f}–{100 * interval[1]:.0f}%"),
            ("Chases won", f"{int((distribution['winner'] == second_team).sum())}/{sims}"),
            ("Super overs", f"{int(distribution['super_over'].sum())}"),
        ]),
        "tabs": [
            {"label": "Scorecard", "blocks": scorecard},
            {"label": "Win probability", "blocks": worm},
            {"label": "Distribution", "blocks": spread},
            {"label": "Players", "blocks": players},
            {"label": "Progression", "blocks": [figure(fan_figure(run["progression"], conditions.overs))]},
            {"label": "Deliveries", "blocks": delivery_blocks},
        ],
    }


@router.get("/runs/{run_id}")
def run_detail(run_id: str, sim: int | None = None):
    return run_view(run_id, get_run(run_id), sim)


@router.get("/runs/{run_id}/replay/{sim}", response_class=HTMLResponse)
def run_replay(run_id: str, sim: int):
    run = get_run(run_id)
    _, seed = sim_seed(run, sim)
    result = replay_for(run, seed)
    xi_map = {plan.name: plan.xi for plan in run["plans"]}
    html = build_replay_html(build_payload(result, xi_map, run["conditions"].venue))
    return HTMLResponse(html, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/runs/{run_id}/simulations.csv")
def run_csv(run_id: str):
    run = get_run(run_id)
    return Response(run["distribution"].to_csv(index=False), media_type="text/csv",
                     headers={"Content-Disposition": 'attachment; filename="simulations.csv"'})


@router.get("/runs/{run_id}/deliveries/{innings}.csv")
def deliveries_csv(run_id: str, innings: int, sim: int | None = None):
    run = get_run(run_id)
    _, seed = sim_seed(run, sim)
    result = replay_for(run, seed)
    chosen = result["first"] if innings == 1 else result["second"]
    balls = chosen.get("ball_by_ball", pd.DataFrame())
    name = f"{chosen['team'].replace(' ', '_').lower()}_deliveries.csv"
    return Response(balls.to_csv(index=False), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------------------
# matchups
# ---------------------------------------------------------------------------

@router.get("/matchup")
def matchup(profile: str = "modern", batter: str = "", bowler: str = "", phase: str = "powerplay",
            innings: int = 1, era: str = "next", venue: str = ""):
    profile = check_profile(profile)
    meta, _, models = cached_artifacts(profile)
    roles = meta.get("roles", {})
    if batter not in roles or bowler not in roles:
        raise HTTPException(400, "pick a batter and a bowler from this data")
    if phase not in PHASE_LABELS or innings not in (1, 2) or era not in era_options(meta):
        raise HTTPException(400, "bad matchup settings")
    venues = meta.get("venues", [])
    venue = venue if venue in venues else ("Wankhede Stadium" if "Wankhede Stadium" in venues else venues[0])
    settings = era_settings(era, meta)
    p = matchup_distribution(meta, models, batter, bowler, phase, settings, venue, innings)
    summary = summarise_outcomes(p)
    record = meta.get("head_to_head_records", {}).get(f"{batter}||{bowler}")
    style_bat, style_bowl = style_of(batter, meta), style_of(bowler, meta)

    bars = go.Figure(go.Bar(
        x=OUTCOMES, y=100 * p, marker={"color": [PALETTE["wicket"] if o == "W" else PALETTE["red"] for o in OUTCOMES]},
        hovertemplate="%{x}: %{y:.1f}%<extra></extra>",
    ))
    bars.update_yaxes(title="%")
    rows = [
        ["Batting hand", HAND_LABELS.get(style_bat["hand"], style_bat["hand"])],
        ["Bowling", KIND_LABELS.get(style_bowl["kind"], style_bowl["kind"])],
    ]
    if record:
        balls, runs, outs = record
        rows.append(["Head to head", f"{runs} runs, {balls} balls, {outs} out · SR {100 * runs / max(1, balls):.0f}"])
    else:
        rows.append(["Head to head", "under 6 balls"])
    vs_kind = meta.get("style_matchups", {}).get("batters", {}).get(batter, {}).get(style_bowl["kind"])
    if vs_kind:
        rows.append([f"{batter} vs {KIND_LABELS.get(style_bowl['kind'], '')}", f"runs ×{vs_kind[0]:.2f} · outs ×{vs_kind[1]:.2f}"])
    vs_hand = meta.get("style_matchups", {}).get("bowlers", {}).get(bowler, {}).get(style_bat["hand"])
    if vs_hand:
        rows.append([f"{bowler} vs {HAND_LABELS.get(style_bat['hand'], '')}-handers",
                     f"runs ×{vs_hand[0]:.2f} · wickets ×{vs_hand[1]:.2f}"])
    pair = meta.get("head_to_head", {}).get(f"{batter}||{bowler}")
    if pair:
        rows.append(["Pair adjustment", f"runs ×{pair[0]:.2f} · outs ×{pair[1]:.2f}"])

    phase_rows = []
    for phase_name in ["powerplay", "middle", "death"]:
        s = summarise_outcomes(matchup_distribution(meta, models, batter, bowler, phase_name, settings, venue, innings))
        phase_rows.append({"Phase": PHASE_LABELS[phase_name], "SR": round(s["sr"]), "Out per ball": f"{100 * s['out']:.1f}%",
                           "Boundary": pct(s["boundary"], 1), "Dot": pct(s["dot"])})
    return {"blocks": [
        metrics([
            ("Strike rate", f"{summary['sr']:.0f}"),
            ("Out per ball", f"{100 * summary['out']:.1f}%"),
            ("Balls per out", f"{1 / max(1e-6, summary['out']):.0f}"),
            ("Boundary", pct(summary["boundary"], 1)),
            ("Dot", pct(summary["dot"], 0)),
        ]),
        figure(chart_layout(bars, height=280)),
        table(pd.DataFrame(rows, columns=["", " "])),
        section("By *phase*", "Powerplay, middle, death"),
        table(pd.DataFrame(phase_rows)),
    ]}


# ---------------------------------------------------------------------------
# model notes
# ---------------------------------------------------------------------------

MODEL_PAGE: dict = {}


@router.get("/model")
def model_notes():
    if not MODEL_PAGE:
        MODEL_PAGE["blocks"] = model_blocks()
    return MODEL_PAGE


def model_blocks() -> list[dict]:
    blocks: list[dict] = []
    cards, reports = [], []
    for profile in profiles():
        meta, report, _ = cached_artifacts(profile)
        best = report.sort_values("log_loss").iloc[0]
        frame = report.copy()
        frame.insert(0, "Profile", PROFILE_LABELS[profile])
        reports.append(frame)
        cards.append({"title": PROFILE_LABELS[profile], "facts": [
            ["Model", MODEL_LABELS.get(str(best["model"]), str(best["model"]))],
            ["Log loss", f"{best['log_loss']:.4f}"],
            ["Deliveries", f"{meta['n_rows']:,}"],
            ["Matches", f"{meta['n_matches']:,}"],
            ["Span", f"{meta['data_start_date'][:4]}–{meta['data_end_date'][:4]}"],
        ]})
    blocks.append({"type": "cards", "cards": cards})

    evaluation = cached_evaluation()
    if evaluation:
        blocks.append(section(f"{evaluation['season']} *holdout*", "Tested on a season it never saw"))
        variant_labels = {"no_era_model": "Shipped", "full": "Era features", "era_blind": "Era features, set to 2022"}
        match_level = evaluation["match_level"]
        rows = []
        for key, label in variant_labels.items():
            values = match_level.get(key)
            if not values:
                continue
            rows.append({
                "Variant": label, "Matches": values["matches"],
                "Avg actual": f"{values['mean_actual_first']:.1f}",
                "Avg predicted": f"{values['mean_predicted_first']:.1f}",
                "Bias": f"{values['bias_first']:+.1f}", "MAE": f"{values['mae_first']:.1f}",
                "80% band hit": pct(values["coverage_80"]), "CRPS": f"{values['crps_first']:.1f}",
                "Win Brier": f"{values['win_brier']:.3f}", "Win log loss": f"{values['win_log_loss']:.3f}",
            })
        seasons = cached_all_seasons()
        if len(seasons) > 1:
            blocks.append(h4("By season"))
            rows_by_season = []
            for row in seasons:
                shape = row.get("first_innings_shape", {})

                def fmt(key, shape=shape):
                    return f"{shape[key]['predicted']:.1f} v {shape[key]['actual']:.1f}" if key in shape else "–"

                rows_by_season.append({
                    "Season": row["season"], "Matches": row["matches"],
                    "1st innings": f"{row['mean_predicted_first']:.0f} v {row['mean_actual_first']:.0f}",
                    "80% band hit": pct(row["coverage_80"]), "Wickets": fmt("wkts"), "Fours": fmt("fours"),
                    "Sixes": fmt("sixes"), "Win Brier": f"{row['win_brier']:.3f}", "Note": row.get("note", ""),
                })
            blocks += [table(pd.DataFrame(rows_by_season)), caption("Predicted v actual, first innings")]
        blocks += [h4("First innings"), table(pd.DataFrame(rows))]
        baselines = match_level.get("baselines", {})
        if baselines:
            blocks.append(caption(f"Coin flip Brier 0.250 · batting first won {pct(baselines['batting_first_rate'])} of settled matches"))
        extremes = (match_level.get("no_era_model") or {}).get("extremes")
        if extremes:
            blocks += [h4("Big totals"), table(pd.DataFrame([
                {"First innings": f"{t}+", "Expected matches": f"{v['expected']:.1f}", "Actual matches": v["actual"]}
                for t, v in extremes.items()
            ])), caption("Expected: the sum over matches of the simulated chance of reaching the total.")]
        ball_rows = pd.DataFrame(evaluation["ball_level"])
        if not ball_rows.empty:
            layer_labels = {"model": "Model only", "all_layers": "All layers", "tuned_layers": "Tuned layers",
                            "tuned_calibrated": "Tuned + class bias"}
            ball_rows["layers"] = ball_rows["layers"].map(layer_labels)
            pivot = ball_rows.pivot_table(index=["variant", "model"], columns="layers", values="log_loss").reset_index()
            order = {key: index for index, key in enumerate(variant_labels)}
            pivot["_order"] = pivot["variant"].map(order)
            pivot = pivot.sort_values(["_order", "model"])
            frame = pd.DataFrame({
                "Variant": pivot["variant"].map(lambda v: variant_labels.get(v, v)),
                "Model": pivot["model"].map(lambda v: MODEL_LABELS.get(v, v)),
            })
            for label in layer_labels.values():
                if label in pivot:
                    frame[label] = pivot[label].map(lambda v: f"{v:.4f}")
            blocks += [h4(f"Per ball · {evaluation['deliveries']:,} deliveries · log loss"), table(frame)]
        matches = cached_evaluation_matches()
        if matches is not None and not matches.empty:
            chart = go.Figure()
            for variant, color in (("no_era_model", PALETTE["yellow"]), ("full", PALETTE["blue_light"])):
                group = matches[matches["variant"] == variant]
                if group.empty:
                    continue
                chart.add_trace(go.Scatter(
                    x=group["actual_first"], y=group["pred_mean"], mode="markers", name=variant_labels[variant],
                    marker={"color": color, "size": 8, "line": {"color": PALETTE["bg"], "width": 1}},
                    customdata=np.column_stack([group["first"], group["second"], group["date"]]),
                    hovertemplate="%{customdata[0]} v %{customdata[1]}, %{customdata[2]}<br>actual %{x} · predicted %{y:.0f}<extra></extra>",
                ))
            low, high = 90, 290
            chart.add_trace(go.Scatter(x=[low, high], y=[low, high], mode="lines",
                                       line={"color": PALETTE["line"], "dash": "dash"}, showlegend=False, hoverinfo="skip"))
            chart.update_xaxes(title="Actual first-innings total", range=[low, high])
            chart.update_yaxes(title="Predicted mean", range=[low, high])
            blocks.append(figure(chart_layout(chart, height=420)))
            shipped = matches[matches["variant"] == "no_era_model"].sort_values("date")
            if not shipped.empty:
                hits = ((shipped["p_first"] > 0.5) == (shipped["first_won"] == 1)).mean()
                inside = ((shipped["actual_first"] >= shipped["pred_p10"]) & (shipped["actual_first"] <= shipped["pred_p90"])).mean()
                blocks += [h4("2026 matches"),
                           caption(f"Favourite won {pct(hits)} · first innings inside the 80% range {pct(inside)}"),
                           table(pd.DataFrame({
                               "Date": shipped["date"],
                               "Batting first": shipped["first"].map(lambda v: SHORT_NAMES.get(v, v)),
                               "Chasing": shipped["second"].map(lambda v: SHORT_NAMES.get(v, v)),
                               "Predicted": [f"{m:.0f} ({lo:.0f}–{hi:.0f})" for m, lo, hi in
                                             zip(shipped["pred_mean"], shipped["pred_p10"], shipped["pred_p90"])],
                               "Actual": shipped["actual_first"].astype(int),
                               "Batting first win": shipped["p_first"].map(lambda v: pct(v)),
                               "Result": shipped["first_won"].map({1.0: "Defended", 0.0: "Chased"}),
                           }))]

    backtest = cached_backtest()
    if backtest is not None and not backtest.empty:
        rows = []
        for low, high in FAVOURITE_BUCKETS:
            group = backtest[(backtest["fav_p"] >= low) & (backtest["fav_p"] < high)]
            if len(group):
                rows.append({"Simulated favourite": f"{100 * low:.0f}–{min(100, 100 * high):.0f}%",
                             "Matches": len(group), "Favourite won": pct(group["fav_won"].mean())})
        blocks += [section("How *favourites* fared", "Backtest"), table(pd.DataFrame(rows)), caption(
            f"{len(backtest)} matches, {backtest['season'].min()}–{backtest['season'].max()} · favourites won {pct(backtest['fav_won'].mean())}")]

    season_players = cached_evaluation_players()
    if evaluation and season_players is not None and not season_players.empty:
        summary = evaluation.get("players", {})
        cols = []
        for kind, unit in (("bat", "runs"), ("bowl", "wickets")):
            group = season_players[(season_players["kind"] == kind) & (season_players["matches"] >= 5)]
            if group.empty:
                continue
            col = [h4(f"Season {unit}")]
            info = summary.get(kind, {})
            if info:
                col.append(caption(f"{info['players']} players · correlation {info['correlation']:.2f}"))
            chart = go.Figure(go.Scatter(
                x=group["actual"], y=group["predicted"], mode="markers",
                marker={"color": PALETTE["yellow"], "size": 7, "opacity": 0.85, "line": {"color": PALETTE["bg"], "width": 1}},
                customdata=np.column_stack([group["player"], group["matches"]]),
                hovertemplate="%{customdata[0]} · %{customdata[1]} matches<br>actual %{x:.0f} · predicted %{y:.0f}<extra></extra>",
                showlegend=False,
            ))
            top = float(max(group["actual"].max(), group["predicted"].max())) * 1.05
            chart.add_trace(go.Scatter(x=[0, top], y=[0, top], mode="lines", line={"color": PALETTE["line"], "dash": "dash"},
                                       showlegend=False, hoverinfo="skip"))
            chart.update_xaxes(title="Actual", range=[0, top])
            chart.update_yaxes(title="Predicted", range=[0, top])
            leaders = group.sort_values("actual", ascending=False).head(10)
            col += [figure(chart_layout(chart, height=360)), table(pd.DataFrame({
                "Player": leaders["player"], "Matches": leaders["matches"].astype(int),
                "Actual": leaders["actual"].round(0).astype(int), "Predicted": leaders["predicted"].round(0).astype(int),
            }))]
            cols.append(col)
        blocks += [section("Season *players*", "Runs and wickets"), columns(*cols)]

    meta, _, _ = cached_artifacts(profiles()[0])
    strengths = meta.get("layer_strengths") or {}
    tuning = meta.get("layer_tuning") or {}
    if strengths:
        names = {"head_to_head": "Head to head", "style": "Style matchups", "environment": "Scoring environment",
                 "venue": "Venue", "matchup": "Player matchup", "position": "Batting position",
                 "chase": "Chase calibration"}
        alone = tuning.get("log_loss_single_layer", {})
        blocks += [section("The *layers*", "On top of the model"), table(pd.DataFrame([
            {"Layer": label, "Strength": f"{float(strengths.get(key, 0.0)):.2f}",
             f"Log loss alone ({tuning.get('season', '')})": f"{alone[key]:.4f}" if key in alone else "–"}
            for key, label in names.items()
        ]))]
        if tuning:
            blocks.append(caption(f"Model only {tuning['log_loss_layers_off']:.4f} · all layers {tuning['log_loss_layers_default']:.4f}"
                                  f" · tuned {tuning['log_loss_tuned']:.4f}"))
        sim_cal = meta.get("sim_calibration") or {}
        if sim_cal:
            blocks.append(caption(f"Simulation calibration: fours ×{sim_cal.get('4', 1):.2f} · sixes ×{sim_cal.get('6', 1):.2f}"
                                  f" · wickets ×{sim_cal.get('W', 1):.2f}"))

    environment = meta.get("season_environment", {})
    if environment:
        seasons_sorted = sorted(environment, key=int)
        chart = go.Figure(go.Bar(
            x=seasons_sorted, y=[environment[s]["rpo"] for s in seasons_sorted],
            marker={"color": [PALETTE["red"] if environment[s]["impact_era"] else PALETTE["blue_light"] for s in seasons_sorted]},
            customdata=[environment[s]["first_innings_avg"] for s in seasons_sorted],
            hovertemplate="%{x}: %{y:.2f} per over · first innings %{customdata:.0f}<extra></extra>",
        ))
        chart.update_yaxes(title="Runs per over", range=[7, 10.5])
        blocks += [section("Scoring by *era*", "Runs per over"), figure(chart_layout(chart, height=300))]

    frame = pd.concat(reports, ignore_index=True)
    frame["model"] = frame["model"].map(lambda v: MODEL_LABELS.get(str(v), str(v)))
    frame = frame.rename(columns={"model": "Model", "log_loss": "Log loss", "accuracy": "Accuracy",
                                  "balanced_accuracy": "Balanced", "macro_f1": "Macro F1"})
    for column, places in {"Log loss": 4, "Accuracy": 3, "Balanced": 3, "Macro F1": 3}.items():
        if column in frame:
            frame[column] = frame[column].map(lambda v, p=places: f"{float(v):.{p}f}")
    blocks += [section("Per-ball *validation*", "Every model"), table(frame)]
    return blocks


async def warm() -> None:
    """Load the models and the model page before the first visitor.
    LAB_WARM=0 skips it, so a small host loads each profile only when used."""
    if os.environ.get("LAB_WARM", "1") == "0":
        return
    loop = asyncio.get_running_loop()
    for profile in profiles():
        await loop.run_in_executor(POOL, cached_artifacts, profile)
    await loop.run_in_executor(POOL, model_notes)

