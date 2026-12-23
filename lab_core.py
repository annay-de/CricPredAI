"""The Lab's logic, without any interface: teams, eras, simulation, charts,
matchups and the model page's data. Used by the Streamlit app (app.py) and
by the web site (web/), so both give the same answers for the same inputs.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from data_pipeline import OUTCOMES, canonicalize_venue, load_player_styles
from engine import (
    Conditions,
    Context,
    Side,
    TeamPlan,
    distribution_frame,
    match_result,
    player_projections,
    simulate_match_batch,
)
from simulator import default_era, representative_seed, shared_artifacts
from theme import WEB_PALETTE as PALETTE

ROOT = Path(__file__).resolve().parent
MONO_FONT = "Work Sans, ui-sans-serif, system-ui, sans-serif"  # the site uses Work Sans only
MAX_SIMULATIONS = 1000

PROFILE_LABELS = {
    "modern": "Modern",
    "lifetime": "All-time",
}

MODEL_LABELS = {
    "xgboost": "XGBoost",
    "calibrated_blend": "Ensemble",
    "sgd_logistic": "Logistic",
    "baseline_prior": "Baseline",
}

# Strengths no worse than the best on the unseen 2026 season (bootstrap by
# match); stronger settings were measurably less accurate, so they are not offered.
GROUND_LEVELS = [0.0, 0.05, 0.1, 0.15, 0.2, 0.25]


def ground_label(level: float) -> str:
    return "Off" if level == 0 else f"{level:.2f}"


def ground_shift(meta: dict, venue: str, strength: float) -> str:
    """Brief summary of what the ground effect does at this venue."""
    effect = (meta.get("venue_effects") or {}).get(canonicalize_venue(venue))
    if not effect:
        return "No recent record for this ground, so the setting has no effect here."
    parts = []
    for outcome, label in (("6", "sixes"), ("4", "fours"), ("W", "wickets")):
        change = round(100 * (math.exp(strength * float(effect.get(outcome, 0.0))) - 1.0))
        parts.append(f"{label} no change" if change == 0 else f"{label} {change:+d}%".replace("-", "−"))
    return f"{venue}: " + " · ".join(parts)
KIND_LABELS = {
    "unknown": "None",
    "right_pace": "Right-arm pace",
    "left_pace": "Left-arm pace",
    "off_spin": "Off-spin",
    "wrist_spin": "Wrist spin",
    "left_spin": "Left-arm spin",
}
HAND_LABELS = {"right": "Right", "left": "Left", "unknown": "Unknown"}
PHASE_LABELS = {"powerplay": "Powerplay", "middle": "Middle", "death": "Death"}

MODERN_XI_A = [
    "RD Rickelton", "RG Sharma", "SA Yadav", "Tilak Varma", "Naman Dhir", "HH Pandya",
    "MJ Santner", "SN Thakur", "TA Boult", "JJ Bumrah", "AM Ghazanfar",
]
MODERN_XI_B = [
    "Shubman Gill", "B Sai Sudharsan", "JC Buttler", "Washington Sundar", "M Shahrukh Khan",
    "R Tewatia", "Rashid Khan", "JO Holder", "K Rabada", "Mohammed Siraj", "M Prasidh Krishna",
]
LEGENDS_XI_A = [
    "SR Tendulkar", "V Sehwag", "CH Gayle", "AB de Villiers", "MS Dhoni", "Yuvraj Singh",
    "JH Kallis", "Harbhajan Singh", "SK Warne", "SL Malinga", "Z Khan",
]
LEGENDS_XI_B = [
    "AC Gilchrist", "BB McCullum", "DA Warner", "V Kohli", "RG Sharma", "SK Raina",
    "SR Watson", "SP Narine", "Rashid Khan", "JJ Bumrah", "DW Steyn",
]

def cached_artifacts(profile: str):
    return shared_artifacts(profile)


SHORT_NAMES = {
    "Chennai Super Kings": "Chennai",
    "Delhi Capitals": "Delhi",
    "Gujarat Titans": "Gujarat",
    "Kolkata Knight Riders": "Kolkata",
    "Lucknow Super Giants": "Lucknow",
    "Mumbai Indians": "Mumbai",
    "Punjab Kings": "Punjab",
    "Rajasthan Royals": "Rajasthan",
    "Royal Challengers Bengaluru": "Bengaluru",
    "Sunrisers Hyderabad": "Hyderabad",
}


@lru_cache(maxsize=None)
def cached_teams() -> dict:
    path = ROOT / "artifacts" / "teams.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"teams": {}}


def franchise_team(franchise: str, players: list[str]) -> dict | None:
    entry = cached_teams().get("teams", {}).get(franchise)
    if not entry:
        return None
    pool = set(players)
    xi = [p for p in entry["xi"] if p in pool]
    if len(xi) != 11:
        return None
    return {
        "name": SHORT_NAMES.get(franchise, franchise),
        "xi": xi,
        "bowlers": [p for p in entry["bowlers"] if p in xi],
        "franchise": franchise,
        "substitute": entry.get("substitute") if entry.get("substitute") in pool else None,
    }


@lru_cache(maxsize=None)
def cached_evaluation() -> dict | None:
    path = ROOT / "artifacts" / "evaluation" / "holdout_2026.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


FAVOURITE_BUCKETS = [(0.5, 0.55), (0.55, 0.6), (0.6, 0.7), (0.7, 1.01)]


@lru_cache(maxsize=None)
def cached_backtest() -> pd.DataFrame | None:
    path = ROOT / "artifacts" / "evaluation" / "backtest_matches.csv"
    if not path.exists():
        return None
    frame = pd.read_csv(path)
    frame["fav_p"] = frame["p_first"].where(frame["p_first"] >= 0.5, 1 - frame["p_first"])
    frame["fav_won"] = ((frame["p_first"] >= 0.5) == (frame["first_won"] == 1)).astype(int)
    return frame


def favourite_record(probability: float) -> tuple[int, float] | None:
    frame = cached_backtest()
    if frame is None:
        return None
    for low, high in FAVOURITE_BUCKETS:
        if low <= probability < high:
            group = frame[(frame["fav_p"] >= low) & (frame["fav_p"] < high)]
            return (len(group), float(group["fav_won"].mean())) if len(group) else None
    return None


@lru_cache(maxsize=None)
def cached_all_seasons() -> list[dict]:
    rows = []
    for path in sorted((ROOT / "artifacts" / "evaluation").glob("holdout_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        shipped = data.get("match_level", {}).get("no_era_model")
        if shipped:
            rows.append({"season": data.get("season"), "note": data.get("note", ""), **shipped})
    return rows


@lru_cache(maxsize=None)
def cached_evaluation_players() -> pd.DataFrame | None:
    path = ROOT / "artifacts" / "evaluation" / "holdout_2026_players.csv"
    return pd.read_csv(path) if path.exists() else None


@lru_cache(maxsize=None)
def cached_evaluation_matches() -> pd.DataFrame | None:
    path = ROOT / "artifacts" / "evaluation" / "holdout_2026_matches.csv"
    return pd.read_csv(path) if path.exists() else None


def chart_layout(figure: go.Figure, height: int = 420) -> go.Figure:
    figure.update_layout(
        height=height,
        margin={"l": 10, "r": 10, "t": 24, "b": 10},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": PALETTE["muted"], "family": MONO_FONT, "size": 11},
        legend={"orientation": "h", "y": 1.1, "x": 0, "font": {"color": PALETTE["ink"]}},
        hoverlabel={
            "bgcolor": PALETTE["surface"],
            "bordercolor": PALETTE["line"],
            "font": {"color": PALETTE["ink"], "family": MONO_FONT},
        },
    )
    for update in (figure.update_xaxes, figure.update_yaxes):
        update(gridcolor=PALETTE["line2"], zeroline=False, linecolor=PALETTE["line"], tickcolor=PALETTE["line"])
    return figure




def pct(value: float, places: int = 0) -> str:
    return f"{100 * value:.{places}f}%"

def valid_preset(candidates: list[str], players: list[str]) -> list[str]:
    result = [player for player in candidates if player in players]
    return result if len(result) == 11 else []


def profile_presets(profile: str, players: list[str]) -> tuple[list[str], list[str]]:
    if profile == "modern":
        a = franchise_team("Royal Challengers Bengaluru", players)
        b = franchise_team("Gujarat Titans", players)
        if a and b:
            return a["xi"], b["xi"]
    if profile == "lifetime":
        first, second = valid_preset(LEGENDS_XI_A, players), valid_preset(LEGENDS_XI_B, players)
    else:
        first, second = valid_preset(MODERN_XI_A, players), valid_preset(MODERN_XI_B, players)
    if first and second:
        return first, second
    return players[:11], players[11:22]


def model_choices(meta: dict, models: dict) -> list[str]:
    return [
        name
        for name in ["xgboost", "calibrated_blend", "sgd_logistic", "baseline_prior"]
        if name in models or name == "baseline_prior" or name in meta.get("model_calibration", {})
    ]


def recommended_bowlers(xi: list[str], meta: dict, count: int = 6) -> list[str]:
    roles = meta.get("roles", {})
    ranked = sorted(
        dict.fromkeys(xi),
        key=lambda player: (
            roles.get(player, {}).get("role") in {"bowler", "all-rounder"},
            float(roles.get(player, {}).get("effective_bowl_balls", 0.0)),
            float(roles.get(player, {}).get("bowling_score", 0.0)),
        ),
        reverse=True,
    )
    primary = [p for p in ranked if roles.get(p, {}).get("role") in {"bowler", "all-rounder"}]
    selected = primary[:count]
    for player in ranked:
        if player not in selected:
            selected.append(player)
        if len(selected) >= min(count, len(xi)):
            break
    return selected


@lru_cache(maxsize=None)
def captain_history() -> tuple[dict, dict]:
    """Matches captained per player, and each franchise's latest captain."""
    path = ROOT / "Data" / "match_captains.csv"
    if not path.exists():
        return {}, {}
    frame = pd.read_csv(path, dtype=str).fillna("")
    frame = frame[frame["captain"] != ""].sort_values("date")
    counts = frame["captain"].value_counts().to_dict()
    latest = frame.groupby("team")["captain"].last().to_dict()
    return counts, latest


def lineup_summary(xi: list[str], meta: dict, bowling: list[str]) -> str:
    lefties = 0
    kinds = {"pace": 0, "spin": 0}
    for player in xi[:7]:
        if style_of(player, meta)["hand"] == "left":
            lefties += 1
    for player in bowling:
        kind = style_of(player, meta)["kind"]
        if kind in {"right_pace", "left_pace"}:
            kinds["pace"] += 1
        elif kind in {"off_spin", "wrist_spin", "left_spin"}:
            kinds["spin"] += 1
    return (
        f"{len(xi)}/11 · {kinds['pace']} pace · {kinds['spin']} spin · {lefties} left-handed in top 7"
    )


def style_of(player: str, meta: dict) -> dict:
    record = meta.get("roles", {}).get(player, {})
    base = meta.get("styles", {}).get(player) or load_player_styles().get(player, {})
    return {
        "hand": record.get("batting_hand") or base.get("hand") or "unknown",
        "kind": record.get("bowling_kind") or base.get("kind") or "unknown",
    }


def wilson_interval(successes: int, total: int) -> tuple[float, float]:
    if total <= 0:
        return 0.0, 0.0
    z = 1.96
    proportion = successes / total
    denominator = 1 + z**2 / total
    center = (proportion + z**2 / (2 * total)) / denominator
    half_width = z * np.sqrt(proportion * (1 - proportion) / total + z**2 / (4 * total**2)) / denominator
    return max(0.0, center - half_width), min(1.0, center + half_width)


ERA_GROUPS = {"pre_impact": (2008, 2022), "impact": (2023, 2100)}


def era_options(meta: dict) -> list[str]:
    seasons = sorted((int(s) for s in meta.get("season_environment", {})), reverse=True)
    return ["next", "legends", "pre_impact", "impact"] + [str(s) for s in seasons]


def era_label(value: str, meta: dict) -> str:
    seasons = sorted(int(s) for s in meta.get("season_environment", {}))
    if value == "next":
        return "Next season"
    if value == "legends":
        return "Legends"
    if value in ERA_GROUPS:
        first, last = ERA_GROUPS[value]
        span = [s for s in seasons if first <= s <= last]
        name = "Pre-Impact era" if value == "pre_impact" else "Impact Player era"
        return f"{name} ({span[0]}–{str(span[-1])[2:]})" if span else name
    return value


def era_settings(value: str, meta: dict) -> dict:
    """Scoring level of the chosen era, from the real seasons. A single season
    uses its own run rate; eras and Legends use the average of their seasons."""
    environment = meta.get("season_environment", {})
    seasons = sorted(environment, key=int)
    if value == "next":
        settings = default_era(meta)
        return {**settings, "legends": False, "season": None}
    if value == "legends":
        rpo = float(np.mean([environment[s]["rpo"] for s in seasons]))
        return {"impact_era": 1, "env_rpo": rpo, "legends": True, "season": None}
    if value in ERA_GROUPS:
        first, last = ERA_GROUPS[value]
        chosen = [s for s in seasons if first <= int(s) <= last]
        rpo = float(np.mean([environment[s]["rpo"] for s in chosen]))
        return {"impact_era": int(value == "impact"), "env_rpo": rpo, "legends": False, "season": int(chosen[-1])}
    record = environment[value]
    return {"impact_era": int(record["impact_era"]), "env_rpo": float(record["rpo"]), "legends": False, "season": int(value)}


def execute(plans, models, meta, model_name, conditions, simulations, seed, profile) -> dict:
    plan_a, plan_b = plans
    seeds = np.arange(int(seed) * 10_000 + 1, int(seed) * 10_000 + 1 + int(simulations))
    batch = simulate_match_batch(plan_a, plan_b, models, meta, model_name, conditions, seeds)
    distribution = distribution_frame(batch)
    projections = player_projections(batch)
    progression = {}
    for innings in (batch.first, batch.second):
        if conditions.situation and innings is batch.first:
            continue
        progression[innings.team] = np.percentile(innings.progression, [10, 25, 50, 75, 90], axis=0).tolist()
    chosen = representative_seed(distribution)
    run = {
        "distribution": distribution,
        "projections": projections,
        "progression": progression,
        "plans": plans,
        "conditions": conditions,
        "model": model_name,
        "profile": profile,
        "meta_ref": profile,
        "simulations": int(simulations),
        "seed": int(seed),
        "shown_seed": chosen,
        "representative_seed": chosen,
        "result": replay_match(plans, models, meta, model_name, conditions, chosen),
    }
    return run


def replay_match(plans, models, meta, model_name, conditions, seed) -> dict:
    one = simulate_match_batch(plans[0], plans[1], models, meta, model_name, conditions, [int(seed)], record=True)
    result = match_result(one, 0, conditions.overs)
    if result["first"] is None:
        target = int(one.targets[0])
        result["first"] = {
            "team": one.first.team,
            "runs": target - 1,
            "wickets": 0,
            "overs": f"{conditions.overs}.0",
            "end_reason": "set",
            "batting_card": pd.DataFrame(),
            "bowling_card": pd.DataFrame(),
            "fall_of_wickets": pd.DataFrame(),
            "ball_by_ball": pd.DataFrame(),
            "over_summary": pd.DataFrame(),
            "rules": {},
            "batting_order": one.first.order,
            "total_balls": conditions.overs * 6,
        }
    return result


def manhattan_figure(result: dict) -> go.Figure:
    figure = go.Figure()
    palette = [PALETTE["team_a"], PALETTE["team_b"]]
    offsets = [-0.19, 0.19]
    for index, innings in enumerate([result["first"], result["second"]]):
        overs = innings.get("over_summary", pd.DataFrame())
        if overs is None or overs.empty:
            continue
        figure.add_trace(
            go.Bar(
                x=overs["over"] + offsets[index],
                y=overs["runs"],
                width=0.36,
                name=innings["team"],
                marker={"color": palette[index], "line": {"width": 0}},
                customdata=np.column_stack([overs["bowler"], overs["wickets"], overs["score"]]),
                hovertemplate="Over %{x:.0f}: %{y} runs<br>%{customdata[0]}<br>wickets %{customdata[1]} · %{customdata[2]}<extra>%{fullData.name}</extra>",
            )
        )
        wicket_overs = overs[overs["wickets"] > 0]
        if not wicket_overs.empty:
            figure.add_trace(
                go.Scatter(
                    x=wicket_overs["over"] + offsets[index],
                    y=wicket_overs["runs"] + 1.5,
                    mode="markers",
                    marker={"color": PALETTE["wicket"], "size": 8, "line": {"color": PALETTE["ink"], "width": 1}},
                    showlegend=False,
                    hoverinfo="skip",
                )
            )
    figure.update_layout(barmode="overlay", bargap=0)
    figure.update_xaxes(title="Over", dtick=2)
    figure.update_yaxes(title="Runs")
    return chart_layout(figure, height=330)


def probability_figure(distribution: pd.DataFrame, first: str, second: str, gl: bool = True) -> go.Figure:
    figure = go.Figure()
    marker_trace = go.Scattergl if gl else go.Scatter
    palette = {first: PALETTE["team_a"], second: PALETTE["team_b"], "Tie": PALETTE["yellow"]}
    for winner, group in distribution.groupby("winner", sort=False):
        figure.add_trace(
            marker_trace(
                x=group["first_runs"],
                y=group["second_runs"],
                mode="markers",
                name=str(winner),
                marker={"color": palette.get(str(winner), PALETTE["muted"]), "size": 7, "opacity": 0.8,
                        "line": {"color": PALETTE["bg"], "width": 1}},
                customdata=np.column_stack([group["sim"], group["margin"]]),
                hovertemplate=f"Simulation %{{customdata[0]}}<br>{first}: %{{x}}<br>{second}: %{{y}}<br>%{{customdata[1]}}<extra>%{{fullData.name}}</extra>",
            )
        )
    low = int(min(distribution["first_runs"].min(), distribution["second_runs"].min())) - 5
    high = int(max(distribution["first_runs"].max(), distribution["second_runs"].max())) + 5
    figure.add_trace(go.Scatter(x=[low, high], y=[low, high], mode="lines", name="Level",
                                line={"color": PALETTE["yellow"], "width": 1, "dash": "dash"}, hoverinfo="skip"))
    figure.update_xaxes(title=first, range=[low, high])
    figure.update_yaxes(title=second, range=[low, high])
    return chart_layout(figure, height=440)


def totals_figure(distribution: pd.DataFrame, first: str, second: str) -> go.Figure:
    figure = go.Figure()
    for column, team, color in [("first_runs", first, PALETTE["team_a"]), ("second_runs", second, PALETTE["team_b"])]:
        figure.add_trace(go.Histogram(x=distribution[column], name=team, opacity=0.75,
                                      marker={"color": color}, xbins={"size": 5}))
    figure.update_layout(barmode="overlay")
    figure.update_xaxes(title="Total")
    figure.update_yaxes(title="Simulations")
    return chart_layout(figure, height=300)


def fan_figure(progression: dict, overs: int) -> go.Figure:
    figure = go.Figure()
    colors = [PALETTE["team_a"], PALETTE["team_b"]]
    fills = ["rgba(189,27,31,0.18)", "rgba(94,128,214,0.16)"]
    x = list(range(1, overs + 1))
    for index, (team, bands) in enumerate(progression.items()):
        p10, p25, p50, p75, p90 = (np.asarray(b) for b in bands)
        color, fill = colors[index % 2], fills[index % 2]
        figure.add_trace(go.Scatter(x=x, y=p90, mode="lines", line={"width": 0}, showlegend=False, hoverinfo="skip"))
        figure.add_trace(go.Scatter(x=x, y=p10, mode="lines", line={"width": 0}, fill="tonexty", fillcolor=fill,
                                    showlegend=False, hoverinfo="skip"))
        figure.add_trace(go.Scatter(x=x, y=p50, mode="lines", name=team, line={"color": color, "width": 2},
                                    customdata=np.column_stack([p10, p90]),
                                    hovertemplate="Over %{x}: %{y:.0f} (%{customdata[0]:.0f}–%{customdata[1]:.0f})<extra>%{fullData.name}</extra>"))
    figure.update_xaxes(title="Over", dtick=2)
    figure.update_yaxes(title="Runs")
    return chart_layout(figure, height=340)


def win_curve(result: dict, models: dict, conditions: Conditions) -> pd.DataFrame | None:
    model = models.get("win_probability")
    if model is None:
        return None
    features = getattr(model, "feature_names_win_", None)
    if features is None:
        return None
    total_balls = conditions.overs * 6
    rows, labels = [], []
    target = int(result["first"]["runs"]) + 1
    for innings_number, innings in ((1, result["first"]), (2, result["second"])):
        balls = innings.get("ball_by_ball", pd.DataFrame())
        if balls is None or balls.empty:
            continue
        legal_count = 0
        for row in balls.itertuples(index=False):
            if row.outcome not in {"WD", "NB"}:
                legal_count += 1
            remaining = max(1, total_balls - legal_count)
            runs = int(row.score)
            required = max(0, target - runs) if innings_number == 2 else 0
            rows.append({
                "innings": innings_number,
                "balls_bowled": legal_count * 120 / total_balls,
                "balls_remaining": remaining * 120 / total_balls,
                "team_runs": runs,
                "team_wicket": int(row.wickets),
                "target": target if innings_number == 2 else 0,
                "runs_required": required,
                "required_run_rate": 6.0 * required / remaining if innings_number == 2 else 0.0,
                "current_run_rate": 6.0 * runs / max(1, legal_count),
                "impact_era": conditions.impact_era,
                "env_rpo": conditions.env_rpo,
            })
            labels.append((innings_number, legal_count, str(row.ball)))
    if not rows:
        return None
    frame = pd.DataFrame(rows)[features]
    p_bat = model.predict_proba(frame)[:, 1]
    out = pd.DataFrame(labels, columns=["innings", "legal", "ball"])
    out["p_first"] = np.where(out["innings"] == 1, p_bat, 1 - p_bat)
    if result["winner"] == result["second"]["team"]:
        out.loc[out.index[-1], "p_first"] = 0.0
    elif result["winner"] == result["first"]["team"]:
        out.loc[out.index[-1], "p_first"] = 1.0
    out["x"] = np.arange(len(out))
    return out


def worm_figure(curve: pd.DataFrame, first: str, second: str) -> go.Figure:
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=curve["x"], y=100 * curve["p_first"], mode="lines", name=first,
                                line={"color": PALETTE["team_a"], "width": 2}, fill="tozeroy",
                                fillcolor="rgba(189,27,31,0.12)", customdata=curve["ball"],
                                hovertemplate="%{customdata}: %{y:.0f}%<extra></extra>"))
    split = curve[curve["innings"] == 2]["x"].min()
    if pd.notna(split):
        figure.add_vline(x=split, line={"color": PALETTE["line"], "dash": "dot"})
    figure.add_hline(y=50, line={"color": PALETTE["line"], "dash": "dash"})
    figure.update_yaxes(title=f"{first} win %", range=[0, 100])
    figure.update_xaxes(title="Ball", showticklabels=False)
    return chart_layout(figure, height=300)


def matchup_distribution(meta, models, batter, bowler, phase, era, venue, innings, model_name="xgboost"):
    conditions = Conditions(venue=venue, impact_era=era["impact_era"], env_rpo=era["env_rpo"],
                            legends=bool(era.get("legends")))
    ctx = Context(models, meta, model_name if model_name in models else "baseline_prior", conditions)
    over = {"powerplay": 2, "middle": 10, "death": 17}[phase]
    runs = {"powerplay": 18, "middle": 80, "death": 145}[phase]
    wickets = {"powerplay": 0, "middle": 2, "death": 4}[phase]
    style_bat, style_bowl = ctx.style(batter), ctx.style(bowler)
    target = 190 if innings == 2 else 0
    frame = pd.DataFrame([{
        "innings": innings, "over": over, "legal_ball": 1, "balls_bowled": over * 6, "balls_remaining": 120 - over * 6,
        "team_runs": runs, "team_wicket": wickets, "wickets_remaining": 10 - wickets,
        "current_run_rate": 6.0 * runs / max(1, over * 6), "batter_runs": 10, "batter_balls": 8,
        "batter_strike_rate": 125.0, "target": target, "runs_required": max(0, target - runs) if target else 0,
        "required_run_rate": 6.0 * max(0, target - runs) / max(1, 120 - over * 6) if target else 0.0,
        "rate_pressure": 0.0, "bat_pos": 3, "impact_era": era["impact_era"], "env_rpo": era["env_rpo"],
        "phase": phase, "batting_team": "Unknown", "bowling_team": "Unknown", "batter": batter, "bowler": bowler,
        "venue": ctx.venue, "toss_decision": "bat", "batter_hand": style_bat["hand"], "bowler_kind": style_bowl["kind"], "league": "ipl",
        "batter_form_sr": ctx.form(batter, "batter_form_sr"), "batter_form_out": ctx.form(batter, "batter_form_out"),
        "bowler_form_econ": ctx.form(bowler, "bowler_form_econ"), "bowler_form_wkt": ctx.form(bowler, "bowler_form_wkt"),
    }])
    empirical = ctx.empirical(batter, bowler, phase, innings, "Unknown", "Unknown").reshape(1, -1)
    probabilities = ctx.model_probabilities(frame, empirical)[0]
    side = Side("x", [], [], [], {})
    factor = ctx.factor(batter, bowler, phase, 3, innings, side, side)
    adjusted = probabilities * factor
    return adjusted / adjusted.sum()


def summarise_outcomes(p: np.ndarray) -> dict:
    index = {o: i for i, o in enumerate(OUTCOMES)}
    legal = 1.0 - p[index["WD"]] - p[index["NB"]]
    runs = sum(p[index[o]] * int(o) for o in ["1", "2", "3", "4", "6"])
    return {
        "sr": 100 * runs / max(1e-6, legal),
        "out": p[index["W"]] / max(1e-6, legal),
        "boundary": (p[index["4"]] + p[index["6"]]) / max(1e-6, legal),
        "dot": p[index["0"]] / max(1e-6, legal),
    }



# ---------------------------------------------------------------------------
# building a match from plain inputs (the web site sends these as JSON)
# ---------------------------------------------------------------------------

def match_problems(teams: list[dict], overs: int, situation: dict | None) -> list[str]:
    """What stops a match from being simulated, in plain words."""
    from simulator import bowling_quota

    quota = bowling_quota(overs)
    minimum = int(np.ceil(overs / quota))
    problems = []
    for team in teams:
        xi = team.get("xi") or []
        if len(xi) != 11:
            problems.append(f"{team.get('name') or 'A team'}: fill all 11 slots.")
        if len(set(xi)) != len(xi):
            problems.append(f"{team.get('name')}: duplicate players.")
        if len(team.get("bowlers") or []) < minimum:
            problems.append(f"{team.get('name')}: pick {minimum}+ bowlers.")
    if len(teams) == 2:
        overlap = sorted(set(teams[0].get("xi") or []) & set(teams[1].get("xi") or []))
        if overlap:
            problems.append(f"In both teams: {', '.join(overlap)}.")
        if teams[0].get("name") == teams[1].get("name"):
            problems.append("Team names must differ.")
    if situation and situation.get("runs", 0) >= situation.get("target", 0):
        problems.append("Score must be below the target.")
    return problems


def build_match(teams: list[dict], *, venue: str, toss_winner: str, toss_decision: str, overs: int,
                impact_rule: bool, era: dict, super_over: bool, situation: dict | None, ground: float):
    """TeamPlans and Conditions from plain dictionaries, as the Lab builds them."""
    plans = []
    for team in teams:
        impact = team.get("impact") or {}
        plans.append(TeamPlan(
            name=team["name"], xi=list(team["xi"]), bowlers=list(team["bowlers"]),
            impact_in=impact.get("in"), impact_out=impact.get("out"), impact_bat_at=impact.get("bat_at"),
            impact_when=impact.get("when", "break"), impact_bowls=bool(impact.get("bowls", False)),
            captain=team.get("captain"),
            bowling_plan={int(k): v for k, v in (team.get("plan") or {}).items() if v},
        ))
    conditions = Conditions(
        venue=venue, toss_winner=toss_winner, toss_decision=toss_decision, overs=int(overs),
        impact_rule=bool(impact_rule), impact_era=int(era["impact_era"]), env_rpo=float(era["env_rpo"]),
        legends=bool(era["legends"]), super_over=bool(super_over), situation=situation, venue_strength=float(ground),
    )
    return plans, conditions
