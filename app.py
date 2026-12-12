from __future__ import annotations

import json
import math
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from data_pipeline import OUTCOMES, canonicalize_venue, load_player_styles
from engine import (
    BOUNDARIES,
    PITCHES,
    Conditions,
    Context,
    Side,
    TeamPlan,
    distribution_frame,
    match_result,
    optimise_team,
    player_projections,
    simulate_match_batch,
)
from particles import particles_html
from replay import build_payload, build_replay_html
from scout import (
    ScoutError,
    career_summary,
    fetch_t20_career,
    load_roster,
    merge_into_meta,
    profile_from_career,
    profile_from_statsguru,
    profile_from_world,
    save_roster,
    search_players,
)
from simulator import (
    available_profiles,
    bowling_quota,
    default_era,
    load_artifacts,
    representative_seed,
)
from theme import APP_CSS, PALETTE
from world_index import directory, ipl_equivalent, load_index

st.set_page_config(
    page_title="CricpredAI",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(APP_CSS, unsafe_allow_html=True)

ROOT = Path(__file__).resolve().parent
MONO_FONT = "JetBrains Mono, ui-monospace, monospace"
MAX_SIMULATIONS = 1000

PROFILE_LABELS = {
    "modern": "Modern",
    "lifetime": "All-time",
    "world": "World",
}

MODEL_LABELS = {
    "xgboost": "XGBoost",
    "calibrated_blend": "Ensemble",
    "sgd_logistic": "Logistic",
    "baseline_prior": "Baseline",
}

PITCH_LABELS = {
    "balanced": "Balanced",
    "flat": "Flat",
    "green": "Green",
    "dry": "Dry",
    "slow": "Slow",
}
BOUNDARY_LABELS = {"normal": "Normal", "short": "Short", "long": "Long"}
GROUND_LEVELS = [0.0, 0.25, 0.5, 1.0, 1.5]
GROUND_LABELS = {0.0: "Off", 0.25: "Tested", 0.5: "Strong", 1.0: "Full", 1.5: "Extra"}
GROUND_NOTES = {
    0.0: "The ground counts only through the model.",
    0.25: "Most accurate on unseen matches.",
    0.5: "Exaggerates the ground. Less accurate, more contrast.",
    1.0: "Exaggerates the ground. Less accurate, more contrast.",
    1.5: "Exaggerates the ground. Less accurate, more contrast.",
}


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


@st.cache_resource(show_spinner=False)
def cached_artifacts(profile: str):
    return load_artifacts(profile)


@st.cache_data(show_spinner=False)
def cached_inferred_kinds() -> dict:
    path = ROOT / "artifacts" / "world" / "inferred_kinds.csv"
    if not path.exists():
        return {}
    frame = pd.read_csv(path)
    return {str(r.key): (str(r.kind), float(r.confidence)) for r in frame.itertuples(index=False)}


@st.cache_resource(show_spinner=False)
def cached_world():
    table, leagues = load_index()
    if table is None:
        return None, None, None
    return table, leagues, directory(table, leagues)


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


@st.cache_data(show_spinner=False)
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
        "form": {},
        "substitute": entry.get("substitute") if entry.get("substitute") in pool else None,
    }


@st.cache_data(show_spinner=False)
def cached_evaluation() -> dict | None:
    path = ROOT / "artifacts" / "evaluation" / "holdout_2026.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


FAVOURITE_BUCKETS = [(0.5, 0.55), (0.55, 0.6), (0.6, 0.7), (0.7, 1.01)]


@st.cache_data(show_spinner=False)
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


@st.cache_data(show_spinner=False)
def cached_all_seasons() -> list[dict]:
    rows = []
    for path in sorted((ROOT / "artifacts" / "evaluation").glob("holdout_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        shipped = data.get("match_level", {}).get("no_era_model")
        if shipped:
            rows.append({"season": data.get("season"), "note": data.get("note", ""), **shipped})
    return rows


@st.cache_data(show_spinner=False)
def cached_evaluation_players() -> pd.DataFrame | None:
    path = ROOT / "artifacts" / "evaluation" / "holdout_2026_players.csv"
    return pd.read_csv(path) if path.exists() else None


@st.cache_data(show_spinner=False)
def cached_evaluation_matches() -> pd.DataFrame | None:
    path = ROOT / "artifacts" / "evaluation" / "holdout_2026_matches.csv"
    return pd.read_csv(path) if path.exists() else None


# ---------------------------------------------------------------------------
# small render helpers
# ---------------------------------------------------------------------------

def section(title: str) -> None:
    st.markdown(f'<div class="sect"><h2>{escape(title)}</h2></div>', unsafe_allow_html=True)


def render_sheet(frame: pd.DataFrame) -> None:
    if frame.empty:
        st.caption("No rows.")
        return
    st.markdown(
        '<div class="sheetwrap">'
        + frame.to_html(index=False, escape=True, classes="sheet", border=0)
        + "</div>",
        unsafe_allow_html=True,
    )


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


def plot(figure: go.Figure) -> None:
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})


def pct(value: float, places: int = 0) -> str:
    return f"{100 * value:.{places}f}%"


# ---------------------------------------------------------------------------
# team-building state helpers
# ---------------------------------------------------------------------------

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


def ordered_lineup_editor(
    players: list[str],
    defaults: list[str],
    form_defaults: dict[str, float],
    key: str,
) -> tuple[list[str], dict[str, float]]:
    default_players = (defaults + [""] * 11)[:11]
    lineup = st.data_editor(
        pd.DataFrame(
            {
                "No.": [str(position) for position in range(1, 12)],
                "Player": default_players,
                "Form": [float(form_defaults.get(p, 0.0)) for p in default_players],
            }
        ),
        key=key,
        width="stretch",
        height=425,
        hide_index=True,
        num_rows="fixed",
        disabled=["No."],
        column_config={
            "No.": st.column_config.TextColumn(width="small"),
            "Player": st.column_config.SelectboxColumn("Player", options=players, required=True, width="medium"),
            "Form": st.column_config.NumberColumn("Form", min_value=-3, max_value=3, step=1, width="small"),
        },
    )
    xi, form = [], {}
    for row in lineup.itertuples(index=False):
        player = row.Player
        if pd.notna(player) and str(player).strip():
            xi.append(str(player).strip())
            value = 0.0 if pd.isna(row.Form) else float(row.Form)
            if value:
                form[xi[-1]] = float(np.clip(value, -3, 3))
    return xi, form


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


def saved_team_store(profile: str) -> dict:
    return st.session_state.setdefault("saved_teams", {}).setdefault(profile, {})


def versioned(prefix: str, side: str, scope: str) -> str:
    version = st.session_state.get(f"v_{prefix}_{side}_{scope}", 0)
    return f"{prefix}_{side}_{scope}_{version}"


def bump(prefix: str, side: str, scope: str) -> None:
    key = f"v_{prefix}_{side}_{scope}"
    st.session_state[key] = st.session_state.get(key, 0) + 1


def load_saved_team(scope: str, side: str, team_name: str) -> None:
    team = saved_team_store(scope).get(team_name)
    if not team:
        return
    st.session_state[f"default_{side}_{scope}"] = team
    for prefix in ["name", "xi", "bowl"]:
        bump(prefix, side, scope)
    st.rerun()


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


def era_options(meta: dict) -> list[str]:
    seasons = sorted((int(s) for s in meta.get("season_environment", {})), reverse=True)
    return ["next"] + [str(s) for s in seasons]


def era_label(value: str, meta: dict) -> str:
    if value == "next":
        return "Next season"
    return value


def era_settings(value: str, meta: dict) -> dict:
    return default_era(meta, None if value == "next" else int(value))


# ---------------------------------------------------------------------------
# simulation
# ---------------------------------------------------------------------------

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


def record_history(run: dict) -> None:
    distribution = run["distribution"]
    conditions = run["conditions"]
    a, b = run["plans"]
    rates = distribution["winner"].value_counts(normalize=True)
    history = st.session_state.setdefault("run_history", [])
    history.insert(
        0,
        {
            "Match": f"{a.name} v {b.name}",
            f"Win A": pct(float(rates.get(a.name, 0.0)), 1),
            "Win B": pct(float(rates.get(b.name, 0.0)), 1),
            "Avg 1st": f"{distribution['first_runs'].mean():.0f}",
            "Avg 2nd": f"{distribution['second_runs'].mean():.0f}",
            "Era": f"{conditions.env_rpo:.1f} rpo",
            "Pitch": PITCH_LABELS.get(conditions.pitch, conditions.pitch),
            "Ground": GROUND_LABELS.get(conditions.venue_strength, "Tested") if conditions.venue_strength is not None else "Tested",
            "Overs": conditions.overs,
            "Impact": "on" if conditions.impact_rule else "off",
            "Sims": len(distribution),
            "Model": MODEL_LABELS.get(run["model"], run["model"]),
        },
    )
    del history[12:]


# ---------------------------------------------------------------------------
# charts
# ---------------------------------------------------------------------------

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


def probability_figure(distribution: pd.DataFrame, first: str, second: str) -> go.Figure:
    figure = go.Figure()
    palette = {first: PALETTE["team_a"], second: PALETTE["team_b"], "Tie": PALETTE["yellow"]}
    for winner, group in distribution.groupby("winner", sort=False):
        figure.add_trace(
            go.Scattergl(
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


# ---------------------------------------------------------------------------
# page chrome
# ---------------------------------------------------------------------------

SITE_URL = "https://annay-de.github.io/"


INTRO = (
    "CricpredAI plays T20 cricket one ball at a time. Each delivery is drawn from a model "
    "trained on 2.1 million balls from the IPL and thirteen other leagues, given the batter, "
    "the bowler, the ground and the state of the match. Pick two elevens and the match is "
    "played hundreds of times; what comes back is a range of outcomes and how likely each one is."
)

HOWTO = [
    ("Pick two teams.", "Load a 2026 side, or choose eleven players in batting order."),
    ("Set bowlers, venue and toss.", ""),
    ("Adjust the optional settings.", "Era, rules, conditions, intent, bowling plan, a mid-match situation."),
    ("Press Simulate.", "Results shows the typical match, the win probability and every simulation. Any one can be replayed."),
    ("Matchups, Scout and Model.", "Batter against bowler, adding unlisted players, and how the model works."),
]

NAV_PAGES = ["Lab", "Results", "Matchups", "Scout", "Model"]


def render_navbar() -> None:
    if "pending_nav" in st.session_state:
        st.session_state["primary_nav"] = st.session_state.pop("pending_nav")
    with st.container(key="navbar"):
        cols = st.columns([1, 3, 1], vertical_alignment="center")
        with cols[0]:
            st.markdown('<div class="brand">CricpredAI</div>', unsafe_allow_html=True)
        with cols[1]:
            st.radio(
                "Primary navigation", NAV_PAGES, horizontal=True,
                label_visibility="collapsed", key="primary_nav",
            )
        with cols[2]:
            st.markdown(
                f'<div class="navlink"><a class="sitelink" href="{SITE_URL}" target="_blank" '
                'rel="noopener noreferrer">annay-de.github.io</a></div>',
                unsafe_allow_html=True,
            )


def render_landing() -> None:
    st.markdown(
        '<section class="landing"><div class="bgimg"></div><div class="frost"></div><div class="shade"></div><div class="streaks"></div>'
        '<div class="hero"><div class="lights"><i></i><i></i><i></i><i></i><i></i></div>'
        '<div class="title">CricpredAI</div><div class="stripe"></div></div>'
        '<svg class="badge" viewBox="0 0 100 100" aria-hidden="true"><defs>'
        '<path id="ring" d="M50,50 m-38,0 a38,38 0 1,1 76,0 a38,38 0 1,1 -76,0"/></defs>'
        '<text><textPath href="#ring" textLength="236" lengthAdjust="spacing">scroll · scroll · scroll · scroll · </textPath></text></svg>'
        '</section>',
        unsafe_allow_html=True,
    )


def render_intro() -> None:
    steps = "".join(
        f"<li>{escape(head)}" + (f" <span>{escape(note)}</span>" if note else "") + "</li>"
        for head, note in HOWTO
    )
    st.markdown(
        f'<div class="intro"><p>{escape(INTRO)}</p>'
        f'<details class="howto"><summary>How to use</summary><ol>{steps}</ol></details></div>',
        unsafe_allow_html=True,
    )


def scout_roster() -> dict:
    if "scout_roster" not in st.session_state:
        st.session_state["scout_roster"] = load_roster()
    return st.session_state["scout_roster"]


# ---------------------------------------------------------------------------
# match builder (shared by Lab)
# ---------------------------------------------------------------------------

def team_inputs(side: str, scope: str, label: str, players: list[str], meta: dict, preset: list[str]) -> dict:
    franchises = list(cached_teams().get("teams", {}))
    if franchises and scope == "modern":
        season = cached_teams().get("season", "")
        pick = st.selectbox(
            f"{season} team", ["–"] + franchises, format_func=lambda v: SHORT_NAMES.get(v, v),
            key=f"franchise_{side}_{scope}",
        )
        if pick != "–" and st.session_state.get(f"franchise_loaded_{side}_{scope}") != pick:
            team = franchise_team(pick, players)
            if team:
                st.session_state[f"default_{side}_{scope}"] = team
                st.session_state[f"franchise_loaded_{side}_{scope}"] = pick
                if team.get("substitute"):
                    st.session_state[f"sub_{side}_{scope}"] = team["substitute"]
                for prefix in ["name", "xi", "bowl"]:
                    bump(prefix, side, scope)
                st.rerun()
    default = st.session_state.get(f"default_{side}_{scope}", {})
    name = st.text_input(f"Team {side.upper()}", default.get("name", label), key=versioned("name", side, scope)).strip()
    xi, form = ordered_lineup_editor(
        players, default.get("xi", preset), default.get("form", {}), key=versioned("xi", side, scope)
    )
    saved_bowlers = [p for p in default.get("bowlers", []) if p in xi]
    bowlers = st.multiselect(
        "Bowlers",
        list(dict.fromkeys(xi)),
        default=saved_bowlers or recommended_bowlers(xi, meta),
        key=versioned("bowl", side, scope),
    )
    st.markdown(f'<div class="lineup-meta">{escape(lineup_summary(xi, meta, bowlers))}</div>', unsafe_allow_html=True)
    team = {"name": name or f"Team {side.upper()}", "xi": xi, "form": form, "bowlers": bowlers}
    can_save = len(xi) == 11 and len(set(xi)) == 11
    if st.button(f"Save {team['name']}", disabled=not can_save, key=f"save_{side}_{scope}", width="stretch"):
        saved_team_store(scope)[team["name"]] = dict(team)
        st.toast(f"Saved {team['name']}")
    return team


def render_match_lab() -> None:
    # After Alt Carbon: the stadium stays pinned while the page slides up over it.
    with st.container(key="hero"):
        render_landing()
    with st.container(key="sheet"):
        render_lab_body()


def render_lab_body() -> None:
    intro_cols = st.columns([1.1, 0.9], vertical_alignment="center")
    with intro_cols[0]:
        render_intro()
    with intro_cols[1]:
        components.html(particles_html(), height=560, scrolling=False)

    section("Data")
    profiles = [p for p in available_profiles() if p in PROFILE_LABELS]
    profile = st.radio(
        "Data profile", profiles,
        format_func=lambda value: PROFILE_LABELS.get(value, value.title()),
        horizontal=True, label_visibility="collapsed", key="profile_selector",
    )
    base_meta, report, models = cached_artifacts(profile)
    roster = scout_roster()
    meta = merge_into_meta(base_meta, roster)
    players = meta.get("players", [])
    preset_a, preset_b = profile_presets(profile, players)
    scope = profile

    controls = st.columns(2)
    with controls[0]:
        model_name = st.selectbox(
            "Model", model_choices(meta, models),
            format_func=lambda value: MODEL_LABELS.get(value, value), key=f"model_{profile}",
        )
    with controls[1]:
        venues = meta.get("venues", [])
        final_venue = cached_teams().get("final", {}).get("venue", "Wankhede Stadium")
        default_venue = final_venue if final_venue in venues else ("Wankhede Stadium" if "Wankhede Stadium" in venues else venues[0])
        venue = st.selectbox("Venue", venues, index=venues.index(default_venue), key=f"venue_{profile}")

    saved = saved_team_store(scope)
    if saved:
        with st.expander("Saved teams"):
            options = [""] + sorted(saved)
            cols = st.columns([1, 0.5, 1, 0.5])
            pick_a = cols[0].selectbox("Team A", options, key=f"load_a_{scope}")
            if cols[1].button("Load A", disabled=not pick_a, key=f"load_a_btn_{scope}", width="stretch"):
                load_saved_team(scope, "a", pick_a)
            pick_b = cols[2].selectbox("Team B", options, key=f"load_b_{scope}")
            if cols[3].button("Load B", disabled=not pick_b, key=f"load_b_btn_{scope}", width="stretch"):
                load_saved_team(scope, "b", pick_b)

    if profile == "modern":
        for side, franchise in (("a", "Royal Challengers Bengaluru"), ("b", "Gujarat Titans")):
            if f"default_{side}_{scope}" not in st.session_state:
                team = franchise_team(franchise, players)
                if team:
                    st.session_state[f"default_{side}_{scope}"] = team
                    if team.get("substitute"):
                        st.session_state.setdefault(f"sub_{side}_{scope}", team["substitute"])

    section("Teams")
    team_cols = st.columns(2)
    with team_cols[0]:
        team_a = team_inputs("a", scope, "Bengaluru" if profile == "modern" else "Legends XI", players, meta, preset_a)
    with team_cols[1]:
        team_b = team_inputs("b", scope, "Gujarat" if profile == "modern" else "All-time XI", players, meta, preset_b)
    section("Match")
    match_cols = st.columns(3)
    with match_cols[0]:
        toss_winner = st.selectbox("Toss", [team_a["name"], team_b["name"]], key=f"toss_{scope}")
    with match_cols[1]:
        toss_decision = st.selectbox("Decision", ["bat", "field"], format_func=lambda v: "Bat" if v == "bat" else "Field",
                                     key=f"decision_{scope}")
    with match_cols[2]:
        simulations = st.slider("Simulations", 50, MAX_SIMULATIONS, 200, 50, key=f"sims_{scope}")
    bats_first = toss_winner if toss_decision == "bat" else (team_b["name"] if toss_winner == team_a["name"] else team_a["name"])

    with st.expander("Era and rules"):
        cols = st.columns([1.2, 1, 1, 1])
        with cols[0]:
            era_value = st.selectbox("Era", era_options(meta), format_func=lambda v: era_label(v, meta), key=f"era_{scope}")
            era = era_settings(era_value, meta)
            st.caption(f"{era['env_rpo']:.2f} runs per over")
        with cols[1]:
            overs = st.slider("Overs", 5, 20, 20, 1, key=f"overs_{scope}")
        with cols[2]:
            impact_rule = st.toggle("Impact Player", value=bool(era["impact_era"]), key=f"impact_{scope}_{era_value}")
        with cols[3]:
            super_over = st.toggle("Super over", value=True, key=f"so_{scope}")

    impact = {"a": {}, "b": {}}
    if impact_rule:
        with st.expander("Impact Player"):
            cols = st.columns(2)
            for column, side, team, other in ((cols[0], "a", team_a, team_b), (cols[1], "b", team_b, team_a)):
                with column:
                    bench = [p for p in players if p not in team["xi"] and p not in other["xi"]]
                    if st.session_state.get(f"sub_{side}_{scope}") not in ["None"] + bench:
                        st.session_state.pop(f"sub_{side}_{scope}", None)
                    sub = st.selectbox(f"{team['name']} substitute", ["None"] + bench, key=f"sub_{side}_{scope}")
                    if sub != "None":
                        out = st.selectbox("Replaces", team["xi"], index=len(team["xi"]) - 1 if team["xi"] else 0,
                                           key=f"out_{side}_{scope}")
                        when = st.radio("Comes on", ["break", "start"], horizontal=True, key=f"when_{side}_{scope}",
                                        format_func=lambda v: "Innings break" if v == "break" else "Whole match")
                        chasing = team["name"] != bats_first
                        bat_at = None
                        if (chasing or when == "start") and team["xi"]:
                            bat_at = st.slider("Bats at", 1, 11, team["xi"].index(out) + 1 if out in team["xi"] else 8,
                                               key=f"batat_{side}_{scope}")
                        bowls = meta.get("roles", {}).get(sub, {}).get("role") in {"bowler", "all-rounder"}
                        impact[side] = {"in": sub, "out": out, "bat_at": bat_at, "when": when, "bowls": bowls}
                        if when == "start":
                            st.caption("Plays the whole match" + (" and bowls" if bowls else ""))
                        else:
                            st.caption("Bowls in the second innings" if not chasing else "Bats in the chase")

    with st.expander("Conditions"):
        cols = st.columns([1.6, 1.2, 0.8])
        with cols[0]:
            pitch = st.radio("Pitch", PITCHES, format_func=lambda v: PITCH_LABELS[v], horizontal=True, key=f"pitch_{scope}")
        with cols[1]:
            boundaries = st.radio("Boundaries", BOUNDARIES, format_func=lambda v: BOUNDARY_LABELS[v], horizontal=True,
                                  key=f"bound_{scope}")
        with cols[2]:
            dew = st.toggle("Dew", value=False, key=f"dew_{scope}")
        tuned = float((meta.get("layer_strengths") or {}).get("venue", 0.25))
        default_level = min(GROUND_LEVELS, key=lambda level: abs(level - tuned))
        ground = st.select_slider(
            "Ground effect", GROUND_LEVELS, value=default_level,
            format_func=lambda v: GROUND_LABELS[v], key=f"ground_{scope}",
        )
        st.caption("How strongly the ground's recent scoring shapes each ball. " + GROUND_NOTES[ground])
        st.caption(ground_shift(meta, venue, ground))

    with st.expander("Batting intent"):
        intents = {}
        cols = st.columns(2)
        for column, side, team in ((cols[0], "a", team_a), (cols[1], "b", team_b)):
            with column:
                st.markdown(f"#### {escape(team['name'])}")
                values = []
                for phase in ["powerplay", "middle", "death"]:
                    values.append(st.slider(PHASE_LABELS[phase], -2.0, 2.0, 0.0, 0.5, key=f"intent_{side}_{phase}_{scope}"))
                intents[side] = tuple(values)

    plans_by_side = {"a": {}, "b": {}}
    with st.expander("Bowling plan"):
        cols = st.columns(2)
        for column, side, team in ((cols[0], "a", team_a), (cols[1], "b", team_b)):
            with column:
                options = ["Auto"] + list(team["bowlers"])
                if impact[side].get("in"):
                    options.append(impact[side]["in"])
                frame = st.data_editor(
                    pd.DataFrame({"Over": [str(i) for i in range(1, overs + 1)], "Bowler": ["Auto"] * overs}),
                    key=f"plan_{side}_{scope}_{overs}",
                    hide_index=True,
                    num_rows="fixed",
                    disabled=["Over"],
                    height=min(36 * overs + 40, 420),
                    column_config={
                        "Over": st.column_config.TextColumn(width="small"),
                        "Bowler": st.column_config.SelectboxColumn(f"{team['name']}", options=options, required=True),
                    },
                )
                plans_by_side[side] = {
                    int(row.Over) - 1: row.Bowler for row in frame.itertuples(index=False) if row.Bowler and row.Bowler != "Auto"
                }

    situation = None
    with st.expander("Situation"):
        chase_on = st.toggle("Start mid-chase", value=False, key=f"chase_{scope}")
        if chase_on:
            cols = st.columns(4)
            target = cols[0].number_input("Target", 1, 400, 180, key=f"tgt_{scope}")
            score = cols[1].number_input("Score", 0, 399, 90, key=f"score_{scope}")
            wickets = cols[2].number_input("Wickets", 0, 9, 3, key=f"wk_{scope}")
            balls_done = cols[3].number_input("Balls bowled", 0, overs * 6 - 1, min(60, overs * 6 - 1), key=f"bd_{scope}")
            situation = {"target": int(target), "runs": int(score), "wickets": int(wickets), "balls": int(balls_done)}
            chaser = team_b["name"] if bats_first == team_a["name"] else team_a["name"]
            st.caption(f"{chaser} chasing")

    seed = st.number_input("Seed", 0, 99_999, 17, 1, key=f"seed_{scope}")

    quota = bowling_quota(overs)
    minimum_bowlers = int(np.ceil(overs / quota))
    problems = []
    for team in (team_a, team_b):
        if len(team["xi"]) != 11:
            problems.append(f"{team['name']}: fill all 11 slots.")
        if len(set(team["xi"])) != len(team["xi"]):
            problems.append(f"{team['name']}: duplicate players.")
        if len(team["bowlers"]) < minimum_bowlers:
            problems.append(f"{team['name']}: pick {minimum_bowlers}+ bowlers.")
    overlap = sorted(set(team_a["xi"]) & set(team_b["xi"]))
    if overlap:
        problems.append(f"In both teams: {', '.join(overlap)}.")
    if team_a["name"] == team_b["name"]:
        problems.append("Team names must differ.")
    if situation and situation["runs"] >= situation["target"]:
        problems.append("Score must be below the target.")
    if problems:
        st.warning(" ".join(problems))

    def build() -> tuple[list[TeamPlan], Conditions]:
        built = []
        for side, team in (("a", team_a), ("b", team_b)):
            built.append(
                TeamPlan(
                    name=team["name"],
                    xi=team["xi"],
                    bowlers=team["bowlers"],
                    impact_in=impact[side].get("in"),
                    impact_out=impact[side].get("out"),
                    impact_bat_at=impact[side].get("bat_at"),
                    impact_when=impact[side].get("when", "break"),
                    impact_bowls=bool(impact[side].get("bowls", False)),
                    form=team["form"],
                    intent=intents.get(side, (0.0, 0.0, 0.0)),
                    bowling_plan=plans_by_side[side],
                )
            )
        built_conditions = Conditions(
            venue=venue,
            toss_winner=toss_winner,
            toss_decision=toss_decision,
            overs=int(overs),
            impact_rule=bool(impact_rule),
            impact_era=int(era["impact_era"]),
            env_rpo=float(era["env_rpo"]),
            pitch=pitch,
            dew=bool(dew),
            boundaries=boundaries,
            super_over=bool(super_over),
            situation=situation,
            venue_strength=float(ground),
        )
        return built, built_conditions

    with st.expander("Optimise"):
        cols = st.columns([1.2, 1.4, 1])
        target_side = cols[0].radio("Team", ["a", "b"], horizontal=True, key=f"opt_side_{scope}",
                                    format_func=lambda v: team_a["name"] if v == "a" else team_b["name"])
        what = cols[1].radio("Tune", ["order", "bowlers"], horizontal=True, key=f"opt_what_{scope}",
                             format_func=lambda v: "Batting order" if v == "order" else "Bowling options")
        opt_sims = cols[2].select_slider("Precision", [60, 100, 160], value=60, key=f"opt_sims_{scope}")
        if st.button("Optimise", key=f"opt_go_{scope}", width="stretch", disabled=bool(problems)):
            plans, conditions = build()
            index = 0 if target_side == "a" else 1
            bar = st.progress(0.0)
            expected = (8 if what == "order" else 12) * 3
            with st.spinner("Optimising..."):
                outcome = optimise_team(
                    plans, models, meta, model_name, conditions, index, what, sims=opt_sims,
                    progress=lambda k: bar.progress(min(1.0, k / expected)),
                )
            bar.empty()
            st.session_state[f"opt_result_{scope}"] = {"side": target_side, "what": what, **outcome}
        result = st.session_state.get(f"opt_result_{scope}")
        if result:
            plan = result["plan"]
            st.markdown(
                f'<div class="lineup-meta">{escape(plan.name)} win {pct(result["start"], 1)} → {pct(result["final"], 1)}'
                f' · {result["evaluations"]} trials × {result["sims"]} sims, confirmed on {result.get("confirm_sims", result["sims"])} fresh sims</div>',
                unsafe_allow_html=True,
            )
            if result["changes"]:
                render_sheet(pd.DataFrame([{"Change": c["change"]} for c in result["changes"]]))
                if st.button("Apply", key=f"opt_apply_{scope}"):
                    side = result["side"]
                    current = team_a if side == "a" else team_b
                    st.session_state[f"default_{side}_{scope}"] = {
                        "name": current["name"],
                        "xi": list(plan.xi),
                        "bowlers": list(plan.bowlers),
                        "form": current["form"],
                    }
                    for prefix in ["name", "xi", "bowl"]:
                        bump(prefix, side, scope)
                    st.session_state.pop(f"opt_result_{scope}", None)
                    st.rerun()
            else:
                st.caption("No change held up")

    if st.button("Simulate", type="primary", width="stretch", disabled=bool(problems)):
        plans, conditions = build()
        with st.spinner("Simulating..."):
            run = execute(plans, models, meta, model_name, conditions, simulations, seed, profile)
        run["roster_snapshot"] = dict(roster)
        st.session_state["latest_run"] = run
        record_history(run)
        st.session_state["pending_nav"] = "Results"
        st.rerun()


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------

def render_results() -> None:
    run = st.session_state.get("latest_run")
    if not run:
        st.markdown('<div class="empty">No simulation yet.</div>', unsafe_allow_html=True)
        return
    render_run(run)


def run_context(run: dict):
    base_meta, _, models = cached_artifacts(run["profile"])
    meta = merge_into_meta(base_meta, run.get("roster_snapshot", {}))
    return meta, models


def render_run(run: dict, key_prefix: str = "") -> None:
    distribution = run["distribution"]
    conditions: Conditions = run["conditions"]
    meta, models = run_context(run)
    first_team = distribution["first_team"].iloc[0]
    second_team = distribution["second_team"].iloc[0]

    section("Replay")
    pick_cols = st.columns([1, 1, 2])
    sims = len(distribution)
    shown_index = int(distribution.index[distribution["seed"] == run["shown_seed"]][0]) + 1
    with pick_cols[0]:
        chosen_sim = st.number_input("Simulation", 1, sims, shown_index, key=f"{key_prefix}pick_sim_{run['seed']}_{sims}")
    with pick_cols[1]:
        st.markdown("<div style='height:29px'></div>", unsafe_allow_html=True)
        if st.button("Typical", key=f"{key_prefix}typical", width="stretch"):
            run["shown_seed"] = run["representative_seed"]
            run["result"] = replay_match(run["plans"], models, meta, run["model"], conditions, run["shown_seed"])
            st.session_state.pop(f"{key_prefix}pick_sim_{run['seed']}_{sims}", None)
            st.rerun()
    chosen_seed = int(distribution.iloc[int(chosen_sim) - 1]["seed"])
    if chosen_seed != run["shown_seed"]:
        run["shown_seed"] = chosen_seed
        run["result"] = replay_match(run["plans"], models, meta, run["model"], conditions, chosen_seed)
    result = run["result"]
    xi_map = {plan.name: plan.xi for plan in run["plans"]}
    if not conditions.situation:
        payload = build_payload(result, xi_map, conditions.venue)
        components.html(build_replay_html(payload), height=680, scrolling=False)

    section("Result")
    rates = distribution["winner"].value_counts(normalize=True)
    p_first = float(rates.get(first_team, 0.0))
    p_second = float(rates.get(second_team, 0.0))
    p_tie = max(0.0, 1.0 - p_first - p_second)
    favourite = first_team if p_first >= p_second else second_team
    win_verb = "win" if result["winner"] != "Tie" else ""
    tie_label = f"<span>tie {100 * p_tie:.0f}%</span>" if p_tie >= 0.005 else ""
    st.markdown(
        '<div class="verdict">'
        f'<div><div class="vk">Simulation {int(chosen_sim)}</div>'
        f'<div class="vh"><em>{escape(result["winner"])}</em> {win_verb} {escape(result["margin"])}</div></div>'
        '<div style="margin-left:auto;text-align:right">'
        f'<div class="vk">Win probability · {sims} sims</div>'
        f'<div class="vp"><small>{escape(favourite)}</small>{100 * max(p_first, p_second):.1f}%</div></div>'
        "</div>"
        '<div class="tug"><div class="tugbar">'
        f'<div class="a" style="width:{100 * p_first:.1f}%"></div>'
        f'<div class="t" style="width:{100 * p_tie:.1f}%"></div>'
        f'<div class="b" style="width:{100 * p_second:.1f}%"></div>'
        "</div><div class=\"tuglbl\">"
        f"<span>{escape(first_team)} {100 * p_first:.0f}%</span>{tie_label}"
        f"<span>{escape(second_team)} {100 * p_second:.0f}%</span>"
        "</div></div>",
        unsafe_allow_html=True,
    )
    record = favourite_record(max(p_first, p_second))
    if record:
        seasons = cached_backtest()["season"]
        st.caption(
            f"Favourites this strong won {pct(record[1])} of {record[0]} backtested matches"
        )
    metric_cols = st.columns(5)
    metric_cols[0].metric(f"{first_team} avg", f"{distribution['first_runs'].mean():.0f}")
    metric_cols[1].metric(f"{second_team} avg", f"{distribution['second_runs'].mean():.0f}")
    interval = wilson_interval(int(round(max(p_first, p_second) * sims)), sims)
    metric_cols[2].metric("95% interval", f"{100 * interval[0]:.0f}–{100 * interval[1]:.0f}%")
    metric_cols[3].metric("Chases won", f"{int((distribution['winner'] == second_team).sum())}/{sims}")
    metric_cols[4].metric("Super overs", f"{int(distribution['super_over'].sum())}")

    tabs = st.tabs(["Scorecard", "Win probability", "Distribution", "Players", "Progression", "Deliveries", "Compare"])

    with tabs[0]:
        plot(manhattan_figure(result))
        for innings in [result["first"], result["second"]]:
            if innings.get("batting_card") is None or innings["batting_card"].empty:
                st.markdown(
                    f'<div class="inn-head"><h3>{escape(innings["team"])}</h3><div class="sc">{innings["runs"]}</div></div>',
                    unsafe_allow_html=True,
                )
                continue
            st.markdown(
                f'<div class="inn-head"><h3>{escape(innings["team"])}</h3>'
                f'<div class="sc">{innings["runs"]}/{innings["wickets"]} '
                f"({escape(innings['overs'])} ov · {escape(innings['end_reason'])})</div></div>",
                unsafe_allow_html=True,
            )
            st.markdown("#### Batting")
            render_sheet(innings["batting_card"])
            st.markdown("#### Bowling")
            render_sheet(innings["bowling_card"])
            if not innings["fall_of_wickets"].empty:
                st.markdown("#### Wickets")
                render_sheet(innings["fall_of_wickets"])

    with tabs[1]:
        curve = win_curve(result, models, conditions)
        if curve is None:
            st.caption("No win-probability model.")
        else:
            plot(worm_figure(curve, result["first"]["team"], result["second"]["team"]))

    with tabs[2]:
        plot(probability_figure(distribution, first_team, second_team))
        plot(totals_figure(distribution, first_team, second_team))
        table = distribution["winner"].value_counts().rename_axis("Outcome").reset_index(name="Simulations")
        table["Probability"] = (table["Simulations"] / sims).map(lambda v: f"{100 * v:.1f}%")
        table["95% interval"] = [
            (lambda i: f"{100 * i[0]:.0f}% – {100 * i[1]:.0f}%")(wilson_interval(int(c), sims)) for c in table["Simulations"]
        ]
        render_sheet(table)
        quantiles = pd.DataFrame(
            {
                "": ["10%", "25%", "Median", "75%", "90%"],
                first_team: np.percentile(distribution["first_runs"], [10, 25, 50, 75, 90]).round(0).astype(int),
                second_team: np.percentile(distribution["second_runs"], [10, 25, 50, 75, 90]).round(0).astype(int),
            }
        )
        render_sheet(quantiles)

    with tabs[3]:
        projections = run["projections"]
        batting = projections[projections["kind"] == "bat"].copy()
        bowling = projections[projections["kind"] == "bowl"].copy()
        if not batting.empty:
            st.markdown("#### Batting")
            batting = batting.sort_values(["Team", "Runs"], ascending=[True, False])
            render_sheet(pd.DataFrame({
                "Team": batting["Team"], "Player": batting["Player"],
                "Bats": batting["Batted"].map(pct), "Runs": batting["Runs"].round(1),
                "Median": batting["Median"].round(0).astype(int), "SR": batting["SR"].round(0).astype(int),
                "30+": batting["30+"].map(pct), "50+": batting["50+"].map(pct),
            }))
        if not bowling.empty:
            st.markdown("#### Bowling")
            bowling = bowling.sort_values(["Team", "Wickets"], ascending=[True, False])
            render_sheet(pd.DataFrame({
                "Team": bowling["Team"], "Player": bowling["Player"],
                "Overs": bowling["Overs"].round(1), "Wickets": bowling["Wickets"].round(2),
                "Econ": bowling["Econ"].round(2), "2+": bowling["2+"].map(pct), "3+": bowling["3+"].map(pct),
            }))

    with tabs[4]:
        plot(fan_figure(run["progression"], conditions.overs))

    with tabs[5]:
        innings_choice = st.radio("Innings", [result["first"]["team"], result["second"]["team"]], horizontal=True,
                                  key=f"{key_prefix}delivery_innings")
        innings = result["first"] if innings_choice == result["first"]["team"] else result["second"]
        balls = innings.get("ball_by_ball", pd.DataFrame())
        if balls is None or balls.empty:
            st.caption("No deliveries.")
        else:
            columns = ["ball", "phase", "bowler", "batter", "outcome", "runs", "extras", "wicket", "dismissal",
                       "score", "wickets", "p_wicket", "p_boundary", "p_extra"]
            render_sheet(balls[columns])
            st.download_button("Download CSV", data=balls.to_csv(index=False).encode("utf-8"),
                               file_name=f"{innings['team'].replace(' ', '_').lower()}_deliveries.csv", mime="text/csv")
        st.download_button("Download all simulations", data=distribution.to_csv(index=False).encode("utf-8"),
                           file_name="simulations.csv", mime="text/csv", key=f"{key_prefix}dl_all")

    with tabs[6]:
        history = st.session_state.get("run_history", [])
        if history:
            render_sheet(pd.DataFrame(history))
            if st.button("Clear", key=f"{key_prefix}clear_history"):
                st.session_state["run_history"] = []
                st.rerun()
        else:
            st.caption("No runs yet.")


# ---------------------------------------------------------------------------
# matchups
# ---------------------------------------------------------------------------

def matchup_distribution(meta, models, batter, bowler, phase, era, venue, pitch, dew, innings, model_name="xgboost"):
    conditions = Conditions(venue=venue, impact_era=era["impact_era"], env_rpo=era["env_rpo"], pitch=pitch, dew=dew)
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
    }])
    empirical = ctx.empirical(batter, bowler, phase, innings, "Unknown", "Unknown").reshape(1, -1)
    probabilities = ctx.model_probabilities(frame, empirical)[0]
    side = Side("x", [], [], [], {}, (0, 0, 0), {})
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


def render_matchups() -> None:
    profiles = [p for p in available_profiles() if p in PROFILE_LABELS]
    profile = st.radio("Data", profiles, format_func=lambda v: PROFILE_LABELS.get(v, v), horizontal=True,
                       label_visibility="collapsed", key="mu_profile")
    base_meta, _, models = cached_artifacts(profile)
    meta = merge_into_meta(base_meta, scout_roster())
    roles = meta.get("roles", {})
    batters = sorted(p for p, r in roles.items() if r.get("bat_balls", 0) >= 30 or r.get("scouted"))
    bowlers = sorted(p for p, r in roles.items() if r.get("bowl_balls", 0) >= 30 or r.get("scouted"))

    section("Matchup")
    cols = st.columns(2)
    batter = cols[0].selectbox("Batter", batters, index=batters.index("V Kohli") if "V Kohli" in batters else 0, key="mu_bat")
    bowler = cols[1].selectbox("Bowler", bowlers, index=bowlers.index("JJ Bumrah") if "JJ Bumrah" in bowlers else 0, key="mu_bowl")
    cols = st.columns([1.4, 1, 1.2, 0.8])
    phase = cols[0].radio("Phase", ["powerplay", "middle", "death"], format_func=lambda v: PHASE_LABELS[v], horizontal=True, key="mu_phase")
    innings = cols[1].radio("Innings", [1, 2], format_func=lambda v: "First" if v == 1 else "Chase", horizontal=True, key="mu_inn")
    era_value = cols[2].selectbox("Era", era_options(meta), format_func=lambda v: era_label(v, meta), key="mu_era")
    dew = cols[3].toggle("Dew", value=False, key="mu_dew")
    venues = meta.get("venues", [])
    cols = st.columns([1.4, 1.6])
    venue = cols[0].selectbox("Venue", venues, index=venues.index("Wankhede Stadium") if "Wankhede Stadium" in venues else 0, key="mu_venue")
    pitch = cols[1].radio("Pitch", PITCHES, format_func=lambda v: PITCH_LABELS[v], horizontal=True, key="mu_pitch")
    era = era_settings(era_value, meta)

    p = matchup_distribution(meta, models, batter, bowler, phase, era, venue, pitch, dew, innings)
    summary = summarise_outcomes(p)
    record = meta.get("head_to_head_records", {}).get(f"{batter}||{bowler}")
    style_bat, style_bowl = style_of(batter, meta), style_of(bowler, meta)

    metric_cols = st.columns(5)
    metric_cols[0].metric("Strike rate", f"{summary['sr']:.0f}")
    metric_cols[1].metric("Out per ball", f"{100 * summary['out']:.1f}%")
    metric_cols[2].metric("Balls per out", f"{1 / max(1e-6, summary['out']):.0f}")
    metric_cols[3].metric("Boundary", pct(summary["boundary"], 1))
    metric_cols[4].metric("Dot", pct(summary["dot"], 0))

    figure = go.Figure(go.Bar(
        x=OUTCOMES, y=100 * p, marker={"color": [PALETTE["wicket"] if o == "W" else PALETTE["red"] for o in OUTCOMES]},
        hovertemplate="%{x}: %{y:.1f}%<extra></extra>",
    ))
    figure.update_yaxes(title="%")
    plot(chart_layout(figure, height=280))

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
        rows.append([f"{bowler} vs {HAND_LABELS.get(style_bat['hand'], '')}-handers", f"runs ×{vs_hand[0]:.2f} · wickets ×{vs_hand[1]:.2f}"])
    pair = meta.get("head_to_head", {}).get(f"{batter}||{bowler}")
    if pair:
        rows.append(["Pair adjustment", f"runs ×{pair[0]:.2f} · outs ×{pair[1]:.2f}"])
    render_sheet(pd.DataFrame(rows, columns=["", " "]))

    section("Phases")
    phase_rows = []
    for phase_name in ["powerplay", "middle", "death"]:
        s = summarise_outcomes(matchup_distribution(meta, models, batter, bowler, phase_name, era, venue, pitch, dew, innings))
        phase_rows.append({"Phase": PHASE_LABELS[phase_name], "SR": round(s["sr"]), "Out per ball": f"{100 * s['out']:.1f}%",
                           "Boundary": pct(s["boundary"], 1), "Dot": pct(s["dot"])})
    render_sheet(pd.DataFrame(phase_rows))


# ---------------------------------------------------------------------------
# model notes
# ---------------------------------------------------------------------------

def render_model_notes() -> None:
    profiles = [p for p in available_profiles() if p in PROFILE_LABELS]
    columns = st.columns(len(profiles))
    reports = []
    for column, profile in zip(columns, profiles, strict=True):
        meta, report, _ = cached_artifacts(profile)
        best = report.sort_values("log_loss").iloc[0]
        frame = report.copy()
        frame.insert(0, "Profile", PROFILE_LABELS[profile])
        reports.append(frame)
        with column:
            st.markdown(
                f'<div class="mcard"><h3>{escape(PROFILE_LABELS[profile])}</h3>'
                '<div class="factgrid">'
                f'<span>Model</span><span>{escape(MODEL_LABELS.get(str(best["model"]), str(best["model"])))}</span>'
                f'<span>Log loss</span><span>{best["log_loss"]:.4f}</span>'
                f'<span>Deliveries</span><span>{meta["n_rows"]:,}</span>'
                f'<span>Matches</span><span>{meta["n_matches"]:,}</span>'
                f'<span>Span</span><span>{meta["data_start_date"][:4]}–{meta["data_end_date"][:4]}</span>'
                "</div></div>",
                unsafe_allow_html=True,
            )

    evaluation = cached_evaluation()
    if evaluation:
        section(f"{evaluation['season']} holdout")
        variant_labels = {
            "no_era_model": "Environment layer",
            "full": "Era features",
            "era_blind": "Era features, set to 2022",
        }
        match_level = evaluation["match_level"]
        rows = []
        for key, label in variant_labels.items():
            values = match_level.get(key)
            if not values:
                continue
            rows.append({
                "Variant": label,
                "Matches": values["matches"],
                "Avg actual": f"{values['mean_actual_first']:.1f}",
                "Avg predicted": f"{values['mean_predicted_first']:.1f}",
                "Bias": f"{values['bias_first']:+.1f}",
                "MAE": f"{values['mae_first']:.1f}",
                "80% band hit": pct(values["coverage_80"]),
                "CRPS": f"{values['crps_first']:.1f}",
                "Win Brier": f"{values['win_brier']:.3f}",
                "Win log loss": f"{values['win_log_loss']:.3f}",
            })
        seasons = cached_all_seasons()
        if len(seasons) > 1:
            st.markdown("#### By season")
            table = []
            for row in seasons:
                shape = row.get("first_innings_shape", {})
                fmt = lambda key: (f"{shape[key]['predicted']:.1f} v {shape[key]['actual']:.1f}" if key in shape else "–")
                table.append({
                    "Season": row["season"],
                    "Matches": row["matches"],
                    "1st innings": f"{row['mean_predicted_first']:.0f} v {row['mean_actual_first']:.0f}",
                    "80% band hit": pct(row["coverage_80"]),
                    "Wickets": fmt("wkts"),
                    "Fours": fmt("fours"),
                    "Sixes": fmt("sixes"),
                    "Win Brier": f"{row['win_brier']:.3f}",
                    "Note": row.get("note", ""),
                })
            render_sheet(pd.DataFrame(table))
            st.caption("Predicted v actual, first innings")
        st.markdown("#### First innings")
        render_sheet(pd.DataFrame(rows))
        baselines = match_level.get("baselines", {})
        if baselines:
            st.caption(f"Coin flip Brier 0.250 · batting first won {pct(baselines['batting_first_rate'])} of settled matches")
        ball_rows = pd.DataFrame(evaluation["ball_level"])
        if not ball_rows.empty:
            layer_labels = {
                "model": "Model only",
                "all_layers": "All layers",
                "tuned_layers": "Tuned layers",
                "tuned_calibrated": "Tuned + class bias",
            }
            ball_rows["layers"] = ball_rows["layers"].map(layer_labels)
            pivot = ball_rows.pivot_table(index=["variant", "model"], columns="layers", values="log_loss").reset_index()
            order = {key: index for index, key in enumerate(variant_labels)}
            pivot["_order"] = pivot["variant"].map(order)
            pivot = pivot.sort_values(["_order", "model"])
            table = pd.DataFrame({
                "Variant": pivot["variant"].map(lambda v: variant_labels.get(v, v)),
                "Model": pivot["model"].map(lambda v: MODEL_LABELS.get(v, v)),
            })
            for label in layer_labels.values():
                if label in pivot:
                    table[label] = pivot[label].map(lambda v: f"{v:.4f}")
            st.markdown(f"#### Per ball · {evaluation['deliveries']:,} deliveries · log loss")
            render_sheet(table)
        matches = cached_evaluation_matches()
        if matches is not None and not matches.empty:
            figure = go.Figure()
            for variant, color in (("no_era_model", PALETTE["yellow"]), ("full", PALETTE["blue_light"])):
                group = matches[matches["variant"] == variant]
                figure.add_trace(go.Scatter(
                    x=group["actual_first"], y=group["pred_mean"], mode="markers", name=variant_labels[variant],
                    marker={"color": color, "size": 8, "line": {"color": PALETTE["bg"], "width": 1}},
                    customdata=np.column_stack([group["first"], group["second"], group["date"]]),
                    hovertemplate="%{customdata[0]} v %{customdata[1]}, %{customdata[2]}<br>actual %{x} · predicted %{y:.0f}<extra></extra>",
                ))
            low, high = 90, 290
            figure.add_trace(go.Scatter(x=[low, high], y=[low, high], mode="lines", line={"color": PALETTE["line"], "dash": "dash"},
                                        showlegend=False, hoverinfo="skip"))
            figure.update_xaxes(title="Actual first-innings total", range=[low, high])
            figure.update_yaxes(title="Predicted mean", range=[low, high])
            plot(chart_layout(figure, height=420))

            shipped = matches[matches["variant"] == "no_era_model"].sort_values("date")
            if not shipped.empty:
                st.markdown("#### 2026 matches")
                hits = ((shipped["p_first"] > 0.5) == (shipped["first_won"] == 1)).mean()
                inside = ((shipped["actual_first"] >= shipped["pred_p10"]) & (shipped["actual_first"] <= shipped["pred_p90"])).mean()
                st.caption(f"Favourite won {pct(hits)} · first innings inside the 80% range {pct(inside)}")
                render_sheet(pd.DataFrame({
                    "Date": shipped["date"],
                    "Batting first": shipped["first"].map(lambda v: SHORT_NAMES.get(v, v)),
                    "Chasing": shipped["second"].map(lambda v: SHORT_NAMES.get(v, v)),
                    "Predicted": [f"{m:.0f} ({lo:.0f}–{hi:.0f})" for m, lo, hi in zip(shipped["pred_mean"], shipped["pred_p10"], shipped["pred_p90"])],
                    "Actual": shipped["actual_first"].astype(int),
                    "Batting first win": shipped["p_first"].map(lambda v: pct(v)),
                    "Result": shipped["first_won"].map({1.0: "Defended", 0.0: "Chased"}),
                }))

    backtest = cached_backtest()
    if backtest is not None and not backtest.empty:
        section("Favourites")
        rows = []
        for low, high in FAVOURITE_BUCKETS:
            group = backtest[(backtest["fav_p"] >= low) & (backtest["fav_p"] < high)]
            if len(group):
                rows.append({
                    "Simulated favourite": f"{100 * low:.0f}–{min(100, 100 * high):.0f}%",
                    "Matches": len(group),
                    "Favourite won": pct(group["fav_won"].mean()),
                })
        render_sheet(pd.DataFrame(rows))
        st.caption(
            f"{len(backtest)} matches, {backtest['season'].min()}–{backtest['season'].max()} · favourites won {pct(backtest['fav_won'].mean())}"
        )

    season_players = cached_evaluation_players()
    if evaluation and season_players is not None and not season_players.empty:
        section("Players")
        summary = evaluation.get("players", {})
        cols = st.columns(2)
        for column, kind, unit in ((cols[0], "bat", "runs"), (cols[1], "bowl", "wickets")):
            group = season_players[(season_players["kind"] == kind) & (season_players["matches"] >= 5)]
            if group.empty:
                continue
            with column:
                info = summary.get(kind, {})
                st.markdown(f"#### Season {unit}")
                if info:
                    st.caption(f"{info['players']} players · correlation {info['correlation']:.2f}")
                figure = go.Figure(go.Scatter(
                    x=group["actual"], y=group["predicted"], mode="markers",
                    marker={"color": PALETTE["yellow"], "size": 7, "opacity": 0.85, "line": {"color": PALETTE["bg"], "width": 1}},
                    customdata=np.column_stack([group["player"], group["matches"]]),
                    hovertemplate="%{customdata[0]} · %{customdata[1]} matches<br>actual %{x:.0f} · predicted %{y:.0f}<extra></extra>",
                    showlegend=False,
                ))
                top = float(max(group["actual"].max(), group["predicted"].max())) * 1.05
                figure.add_trace(go.Scatter(x=[0, top], y=[0, top], mode="lines", line={"color": PALETTE["line"], "dash": "dash"},
                                            showlegend=False, hoverinfo="skip"))
                figure.update_xaxes(title="Actual", range=[0, top])
                figure.update_yaxes(title="Predicted", range=[0, top])
                plot(chart_layout(figure, height=360))
                leaders = group.sort_values("actual", ascending=False).head(10)
                render_sheet(pd.DataFrame({
                    "Player": leaders["player"],
                    "Matches": leaders["matches"].astype(int),
                    "Actual": leaders["actual"].round(0).astype(int),
                    "Predicted": leaders["predicted"].round(0).astype(int),
                }))

    meta, _, _ = cached_artifacts(profiles[0])
    strengths = meta.get("layer_strengths") or {}
    tuning = meta.get("layer_tuning") or {}
    if strengths:
        section("Layers")
        names = {
            "head_to_head": "Head to head",
            "style": "Style matchups",
            "environment": "Scoring environment",
            "venue": "Venue",
            "matchup": "Player matchup",
            "position": "Batting position",
            "chase": "Chase calibration",
        }
        alone = tuning.get("log_loss_single_layer", {})
        rows = [
            {
                "Layer": label,
                "Strength": f"{float(strengths.get(key, 0.0)):.2f}",
                f"Log loss alone ({tuning.get('season', '')})": f"{alone[key]:.4f}" if key in alone else "–",
            }
            for key, label in names.items()
        ]
        render_sheet(pd.DataFrame(rows))
        if tuning:
            st.caption(
                f"Model only {tuning['log_loss_layers_off']:.4f} · all layers {tuning['log_loss_layers_default']:.4f}"
                f" · tuned {tuning['log_loss_tuned']:.4f}"
            )
        sim_cal = meta.get("sim_calibration") or {}
        if sim_cal:
            st.caption(
                f"Simulation calibration: fours ×{sim_cal.get('4', 1):.2f} · sixes ×{sim_cal.get('6', 1):.2f}"
                f" · wickets ×{sim_cal.get('W', 1):.2f}"
            )

    environment = meta.get("season_environment", {})
    if environment:
        section("Eras")
        seasons = sorted(environment, key=int)
        figure = go.Figure(go.Bar(
            x=seasons, y=[environment[s]["rpo"] for s in seasons],
            marker={"color": [PALETTE["red"] if environment[s]["impact_era"] else PALETTE["blue_light"] for s in seasons]},
            customdata=[environment[s]["first_innings_avg"] for s in seasons],
            hovertemplate="%{x}: %{y:.2f} per over · first innings %{customdata:.0f}<extra></extra>",
        ))
        figure.update_yaxes(title="Runs per over", range=[7, 10.5])
        plot(chart_layout(figure, height=300))

    _, leagues, _ = cached_world()
    if leagues:
        section("Leagues")
        effects = leagues["effects"]
        names = leagues["names"]
        rows = []
        for league in sorted(effects["bat_run"], key=lambda l: names.get(l, l)):
            rows.append({
                "League": names.get(league, league),
                "Players": leagues["leagues"].get(league, {}).get("players", 0),
                "Shared with others": effects["bat_run"][league]["shared_players"],
                "Batting runs": f"×{np.exp(-effects['bat_run'][league]['effect']):.2f}",
                "Dismissals": f"×{np.exp(-effects['bat_out'][league]['effect']):.2f}",
                "Runs conceded": f"×{np.exp(-effects['bowl_run'][league]['effect']):.2f}",
                "Wickets": f"×{np.exp(-effects['bowl_wkt'][league]['effect']):.2f}",
            })
        render_sheet(pd.DataFrame(rows))

    section("Validation")
    table = pd.concat(reports, ignore_index=True)
    table["model"] = table["model"].map(lambda v: MODEL_LABELS.get(str(v), str(v)))
    table = table.rename(columns={"model": "Model", "log_loss": "Log loss", "accuracy": "Accuracy",
                                  "balanced_accuracy": "Balanced", "macro_f1": "Macro F1"})
    for column, places in {"Log loss": 4, "Accuracy": 3, "Balanced": 3, "Macro F1": 3}.items():
        if column in table:
            table[column] = table[column].map(lambda v, p=places: f"{float(v):.{p}f}")
    render_sheet(table)


# ---------------------------------------------------------------------------
# the scout
# ---------------------------------------------------------------------------

def sign_scout_player(name: str, profile: dict, career: dict | None, source: str) -> None:
    roster = scout_roster()
    roster[name] = {"profile": profile, "career": career or {}, "source": source}
    save_roster(roster)
    st.session_state["scout_signed_message"] = f"{name} signed."


BOWLER_TYPE_LABELS = {"pace": "Pace", "spin": "Spin", "none": "No"}


def style_controls(prefix: str, hand_default: str = "right", kind_default: str = "unknown") -> tuple[int, str, str]:
    cols = st.columns([0.8, 1, 1.4])
    position = cols[0].number_input("Position", 1, 11, 4, key=f"{prefix}_pos")
    hands = ["right", "left"]
    hand = cols[1].radio("Bats", hands, index=hands.index(hand_default) if hand_default in hands else 0,
                         format_func=lambda v: HAND_LABELS[v], horizontal=True, key=f"{prefix}_hand")
    kinds = list(KIND_LABELS)
    kind = cols[2].selectbox("Bowls", kinds, index=kinds.index(kind_default) if kind_default in kinds else 0,
                             format_func=lambda v: KIND_LABELS[v], key=f"{prefix}_kind")
    return int(position), hand, kind


def render_scout() -> None:
    scout_profile = "modern"
    meta, _, _ = cached_artifacts(scout_profile)
    roster = scout_roster()

    signed_message = st.session_state.pop("scout_signed_message", None)
    if signed_message:
        st.success(signed_message)

    table, leagues, people = cached_world()
    if people is not None:
        section("World")
        query = st.text_input("Player", key="wd_query", placeholder="Name")
        matches = people
        if query.strip():
            matches = people[people["label"].str.contains(query.strip(), case=False, regex=False)]
        matches = matches.head(60)
        if matches.empty:
            st.caption("No match.")
        else:
            labels = {f"{r.label} · {r.leagues} · {int(r.matches)} matches": r.key for r in matches.itertuples(index=False)}
            choice = st.selectbox("Results", list(labels), key="wd_pick")
            key = labels[choice]
            person = people[people["key"] == key].iloc[0]
            recent = st.radio("Weighting", ["recent", "career"], format_func=lambda v: "Recent" if v == "recent" else "Career",
                              horizontal=True, key="wd_weight") == "recent"
            record = ipl_equivalent(table, leagues, key, recent=recent)
            render_sheet(pd.DataFrame(record["by_league"]).fillna("–"))
            totals = record["totals"]
            parts = []
            if totals["bat_balls"] >= 1:
                parts.append(f"SR {100 * totals['bat_runs'] / totals['bat_balls']:.0f}")
                if totals["bat_outs"] > 0:
                    parts.append(f"avg {totals['bat_runs'] / totals['bat_outs']:.1f}")
            if totals["bowl_balls"] >= 1:
                parts.append(f"econ {6 * totals['bowl_runs'] / totals['bowl_balls']:.2f}")
                if totals["bowl_wkts"] > 0:
                    parts.append(f"{totals['bowl_balls'] / totals['bowl_wkts']:.0f} balls per wicket")
            st.caption("IPL equivalent: " + " · ".join(parts))
            known = load_player_styles().get(person["name"], {})
            inferred = cached_inferred_kinds().get(str(key))
            kind_default = known.get("kind") or (inferred[0] if inferred else "unknown")
            position, hand, kind = style_controls(f"wd_{key}", known.get("hand", "right"), kind_default)
            if inferred and not known.get("kind"):
                st.caption(f"Bowling type inferred · {pct(inferred[1])}")
            name = str(person["label"])
            if name in meta.get("players", []):
                # Keep the IPL identity separate: the outcome model already knows
                # the IPL name, so a world profile under it would count twice.
                name = f"{name} (world)"
            if st.button(f"Sign {name}", key="wd_sign"):
                profile = profile_from_world(name=name, meta=meta, record=record, preferred_position=position,
                                             batting_hand=hand, bowling_kind=kind)
                sign_scout_player(name, profile, None, "cricsheet")
                st.rerun()

    with st.expander("ESPNcricinfo"):
        search_columns = st.columns([2, 1])
        with search_columns[0]:
            query = st.text_input("Player", key="sc_query", placeholder="Name")
        with search_columns[1]:
            st.markdown("<div style='height:29px'></div>", unsafe_allow_html=True)
            if st.button("Search", key="sc_search", width="stretch") and query:
                try:
                    st.session_state["sc_results"] = search_players(query)
                    st.session_state.pop("sc_career", None)
                except ScoutError as exc:
                    st.session_state.pop("sc_results", None)
                    st.warning(str(exc))
        results = st.session_state.get("sc_results") or []
        if results:
            labels = {f"{r['name']}" + (f" · {r['country']}" if r.get("country") else ""): r for r in results}
            pick_columns = st.columns([2, 1])
            with pick_columns[0]:
                chosen_label = st.selectbox("Results", list(labels), key="sc_pick")
            with pick_columns[1]:
                st.markdown("<div style='height:29px'></div>", unsafe_allow_html=True)
                if st.button("Fetch", key="sc_fetch", width="stretch"):
                    chosen = labels[chosen_label]
                    try:
                        with st.spinner("Fetching..."):
                            st.session_state["sc_career"] = fetch_t20_career(chosen["id"])
                        st.session_state["sc_career_name"] = chosen["name"]
                    except ScoutError as exc:
                        st.session_state.pop("sc_career", None)
                        st.warning(str(exc))
        career = st.session_state.get("sc_career")
        if career:
            career_name = st.session_state.get("sc_career_name", "Player")
            st.caption(f"{career_name}: {career_summary(career)}")
            position, hand, kind = style_controls("sc_fetched")
            trust = st.slider("Trust", 0.1, 1.0, 0.5, 0.05, key="sc_trust")
            if st.button(f"Sign {career_name}", key="sc_sign"):
                profile = profile_from_statsguru(name=career_name, meta=meta, career=career, preferred_position=position,
                                                 bowler_type="none", trust=trust, batting_hand=hand, bowling_kind=kind)
                sign_scout_player(career_name, profile, career, "espncricinfo")
                st.session_state.pop("sc_career", None)
                st.rerun()

    with st.expander("Add manually"):
        manual_name = st.text_input("Name", key="scm_name")
        stat_columns = st.columns(4)
        m_innings = stat_columns[0].number_input("Bat innings", 0, 1000, 0, key="scm_inns")
        m_runs = stat_columns[1].number_input("Runs", 0, 30000, 0, key="scm_runs")
        m_balls = stat_columns[2].number_input("Balls faced", 0, 30000, 0, key="scm_bf")
        m_outs = stat_columns[3].number_input("Dismissals", 0, 1000, 0, key="scm_outs")
        bowl_columns = st.columns(3)
        m_bballs = bowl_columns[0].number_input("Balls bowled", 0, 30000, 0, key="scm_bb")
        m_bruns = bowl_columns[1].number_input("Runs conceded", 0, 40000, 0, key="scm_br")
        m_wkts = bowl_columns[2].number_input("Wickets", 0, 1000, 0, key="scm_bw")
        m_position, m_hand, m_kind = style_controls("sc_manual")
        m_trust = st.slider("Trust", 0.1, 1.0, 0.5, 0.05, key="scm_trust")
        can_sign = bool(manual_name.strip()) and (m_balls > 0 or m_bballs > 0)
        if st.button("Sign", key="scm_sign", disabled=not can_sign):
            profile = profile_from_career(
                name=manual_name.strip(), meta=meta, bat_innings=m_innings, bat_runs=m_runs, bat_balls=m_balls,
                bat_outs=m_outs, bowl_balls=m_bballs, bowl_runs=m_bruns, bowl_wickets=m_wkts,
                preferred_position=m_position, trust=m_trust, batting_hand=m_hand, bowling_kind=m_kind, source="manual",
            )
            sign_scout_player(manual_name.strip(), profile, None, "manual")
            st.rerun()

    if roster:
        section("Signed")
        for player_name in sorted(roster):
            profile = roster[player_name]["profile"]
            row = st.columns([2.4, 3, 0.8])
            row[0].markdown(f"#### {escape(player_name)}")
            row[1].caption(
                f"{profile['role']} · SR {100 * profile['bat_runs_per_ball']:.0f} · econ {6 * profile['bowl_runs_per_ball']:.2f}"
                f" · {KIND_LABELS.get(profile.get('bowling_kind', 'unknown'), '')}"
            )
            if row[2].button("Remove", key=f"sc_rel_{player_name}"):
                roster.pop(player_name, None)
                save_roster(roster)
                st.rerun()
        st.caption("Signed players appear in the Lab.")


# ---------------------------------------------------------------------------
# shell
# ---------------------------------------------------------------------------

render_navbar()
navigation = st.session_state.get("primary_nav", "Lab")
if navigation != "Lab":
    st.markdown('<div class="page-top"></div>', unsafe_allow_html=True)

if navigation == "Lab":
    render_match_lab()
elif navigation == "Results":
    render_results()
elif navigation == "Matchups":
    render_matchups()
elif navigation == "Scout":
    render_scout()
else:
    render_model_notes()


@st.cache_resource(show_spinner=False)
def logo_data_uri(path: str) -> str:
    import base64

    data = Path(path).read_bytes()
    kind = "png" if path.endswith(".png") else "webp"
    return f"data:image/{kind};base64," + base64.b64encode(data).decode()


linkedin_logo = logo_data_uri(str(ROOT / "assets" / "linkedin_small.png"))
x_logo = logo_data_uri(str(ROOT / "assets" / "x_small.png"))

st.markdown(
    '<div class="footer"><span>Annay De</span>'
    f'<a class="applogo" href="{SITE_URL}" target="_blank" rel="noopener noreferrer" aria-label="Website"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#DAD2C8" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg></a>'
    f'<a class="applogo" href="https://www.linkedin.com/in/annayde/" target="_blank" rel="noopener noreferrer" aria-label="LinkedIn"><img src="{linkedin_logo}" alt="LinkedIn"></a>'
    f'<a class="applogo" href="https://x.com/AnnayDe_" target="_blank" rel="noopener noreferrer" aria-label="X"><img src="{x_logo}" alt="X"></a>'
    "</div>",
    unsafe_allow_html=True,
)
