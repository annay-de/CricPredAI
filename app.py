from __future__ import annotations

import os
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from data_pipeline import OUTCOMES
from engine import Conditions, TeamPlan, optimise_team
from particles import particles_html
from liquid_metal import liquid_metal_html
from replay import build_payload, build_replay_html
from simulator import available_profiles, bowling_quota
from theme import APP_CSS, PALETTE
from lab_core import (  # the Lab's logic, shared with the web site
    FAVOURITE_BUCKETS, GROUND_LEVELS, HAND_LABELS, KIND_LABELS, 
    MAX_SIMULATIONS, MODEL_LABELS, PHASE_LABELS, PROFILE_LABELS, ROOT,
    SHORT_NAMES, cached_all_seasons, cached_artifacts, cached_backtest, cached_evaluation,
    cached_evaluation_matches, cached_evaluation_players, cached_teams, captain_history, chart_layout,
    era_label, era_options, era_settings, execute, fan_figure, favourite_record, franchise_team, ground_label,
    ground_shift, lineup_summary, manhattan_figure, matchup_distribution, model_choices, pct,
    probability_figure, profile_presets, recommended_bowlers, replay_match, style_of, summarise_outcomes,
    totals_figure, wilson_interval, win_curve, worm_figure,
)

st.set_page_config(
    page_title="CricpredAI",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(APP_CSS, unsafe_allow_html=True)


def moved_to() -> str:
    """The new site's address once it is live: NEW_SITE_URL in the
    environment or in Streamlit secrets. While it is unset, the Lab runs here."""
    url = os.environ.get("NEW_SITE_URL", "")
    if not url:
        try:
            url = str(st.secrets.get("NEW_SITE_URL", ""))
        except Exception:
            url = ""
    return url.strip()


if moved_to():
    target = escape(moved_to(), quote=True)
    st.markdown(
        f'<div class="empty">CricpredAI has moved to <a href="{target}" style="color:var(--yel)">{target}</a></div>'
        f'<meta http-equiv="refresh" content="3; url={target}">',
        unsafe_allow_html=True,
    )
    st.stop()




# ---------------------------------------------------------------------------
# small render helpers
# ---------------------------------------------------------------------------

def plot(figure: go.Figure) -> None:
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})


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




# ---------------------------------------------------------------------------
# team-building state helpers
# ---------------------------------------------------------------------------


def ordered_lineup_editor(players: list[str], defaults: list[str], key: str) -> list[str]:
    default_players = (defaults + [""] * 11)[:11]
    lineup = st.data_editor(
        pd.DataFrame(
            {
                "No.": [str(position) for position in range(1, 12)],
                "Player": default_players,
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
            "Player": st.column_config.SelectboxColumn("Player", options=players, required=True, width="large"),
        },
    )
    xi = []
    for row in lineup.itertuples(index=False):
        player = row.Player
        if pd.notna(player) and str(player).strip():
            xi.append(str(player).strip())
    return xi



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



def captain_input(side: str, scope: str, xi: list[str], meta: dict, franchise: str | None) -> str | None:
    if not xi:
        return None
    counts, latest = captain_history()
    guess = latest.get(franchise or "", "")
    if guess not in xi:
        guess = max(xi, key=lambda p: counts.get(p, 0))
    options = list(dict.fromkeys(xi))
    captain = st.selectbox("Captain", options, index=options.index(guess) if guess in options else 0,
                           key=f"captain_{side}_{scope}_{'_'.join(sorted(options))[:60]}")
    habits = (meta.get("bowling_choice") or {}).get("captains", {})
    if captain not in habits:
        st.caption("No captaincy record: bowling changes follow the league's habits.")
    return captain



# ---------------------------------------------------------------------------
# simulation
# ---------------------------------------------------------------------------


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
            "Ground": ground_label(conditions.venue_strength) if conditions.venue_strength is not None else "0.25",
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


# ---------------------------------------------------------------------------
# page chrome
# ---------------------------------------------------------------------------

SITE_URL = "https://annay-de.github.io/"


def auction_url() -> str:
    """The auction server's address, once deployed: AUCTION_URL in the
    environment or in Streamlit secrets. No link is shown until it is set."""
    url = os.environ.get("AUCTION_URL", "")
    if not url:
        try:
            url = str(st.secrets.get("AUCTION_URL", ""))
        except Exception:
            url = ""
    return url.strip()


INTRO = (
    "CricpredAI plays T20 cricket one ball at a time. Each delivery is drawn from a model "
    "trained on 2.1 million balls from the IPL and thirteen other leagues, given the batter, "
    "the bowler, the ground and the state of the match. Pick two elevens and the match is "
    "played hundreds of times; what comes back is a range of outcomes and how likely each one is."
)

HOWTO = [
    ("Pick two teams.", "Load a 2026 side, or choose eleven players in batting order."),
    ("Set bowlers, venue and toss.", ""),
    ("Adjust the optional settings.", "Era, rules, ground, bowling plan, a mid-match situation."),
    ("Press Simulate.", "Results shows the typical match, the win probability and every simulation. Any one can be replayed."),
    ("Matchups and Model.", "Batter against bowler, and how the model works."),
]

NAV_PAGES = ["Lab", "Results", "Matchups", "Model"]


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
            auction = auction_url()
            auction_link = (f'<a class="sitelink" href="{auction}" target="_blank" rel="noopener noreferrer">Auction</a> '
                            if auction else "")
            st.markdown(
                f'<div class="navlink">{auction_link}<a class="sitelink" href="{SITE_URL}" target="_blank" '
                'rel="noopener noreferrer">annay-de.github.io</a></div>',
                unsafe_allow_html=True,
            )


def render_landing() -> None:
    st.markdown(
        '<section class="landing"><div class="dim"></div><div class="shade"></div>'
        '<div class="hero"><div class="marquee"><div class="floods"><div class="tower"></div><div class="tower"></div><div class="tower"></div><div class="tower"></div></div>'
        '<div class="title">CricpredAI</div></div><div class="stripe"></div></div>'
        ''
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
    xi = ordered_lineup_editor(
        players, default.get("xi", preset), key=versioned("xi", side, scope)
    )
    saved_bowlers = [p for p in default.get("bowlers", []) if p in xi]
    bowlers = st.multiselect(
        "Bowlers",
        list(dict.fromkeys(xi)),
        default=saved_bowlers or recommended_bowlers(xi, meta),
        key=versioned("bowl", side, scope),
    )
    st.markdown(f'<div class="lineup-meta">{escape(lineup_summary(xi, meta, bowlers))}</div>', unsafe_allow_html=True)
    captain = captain_input(side, scope, xi, meta, default.get("franchise"))
    team = {"name": name or f"Team {side.upper()}", "xi": xi, "bowlers": bowlers, "captain": captain}
    can_save = len(xi) == 11 and len(set(xi)) == 11
    if st.button(f"Save {team['name']}", disabled=not can_save, key=f"save_{side}_{scope}", width="stretch"):
        saved_team_store(scope)[team["name"]] = dict(team)
        st.toast(f"Saved {team['name']}")
    return team


def render_match_lab() -> None:
    # After Alt Carbon: the floodlit wordmark stays pinned while the page slides up over it.
    with st.container(key="hero"):
        render_landing()
    with st.container(key="sheet"):
        render_lab_body()


def render_lab_body() -> None:
    intro_cols = st.columns([1.1, 0.9], vertical_alignment="center")
    with intro_cols[0]:
        render_intro()
    with intro_cols[1]:
        st.iframe(particles_html(), height=560)

    section("Data")
    profiles = [p for p in available_profiles() if p in PROFILE_LABELS]
    profile = st.radio(
        "Data profile", profiles,
        format_func=lambda value: PROFILE_LABELS.get(value, value.title()),
        horizontal=True, label_visibility="collapsed", key="profile_selector",
    )
    meta, report, models = cached_artifacts(profile)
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
            options = era_options(meta)
            default_era_value = "legends" if profile == "lifetime" else "next"
            era_value = st.selectbox("Era", options, index=options.index(default_era_value),
                                     format_func=lambda v: era_label(v, meta), key=f"era_{scope}")
            era = era_settings(era_value, meta)
            st.caption(f"{era['env_rpo']:.2f} runs per over" + (" · everyone at their peak" if era["legends"] else ""))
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

    with st.expander("Ground"):
        tuned = float((meta.get("layer_strengths") or {}).get("venue", 0.25))
        default_level = min(GROUND_LEVELS, key=lambda level: abs(level - min(tuned, GROUND_LEVELS[-1])))
        ground = st.select_slider(
            "Ground effect", GROUND_LEVELS, value=default_level,
            format_func=ground_label, key=f"ground_{scope}",
        )
        st.caption("How strongly the ground's own scoring pattern shapes each ball. Higher settings were less accurate on unseen matches, so 0.25 is the top.")
        st.caption(ground_shift(meta, venue, ground))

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
                    captain=team.get("captain"),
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
            legends=bool(era["legends"]),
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
    meta, _, models = cached_artifacts(run["profile"])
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
        st.iframe(build_replay_html(payload), height=680)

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


def render_matchups() -> None:
    profiles = [p for p in available_profiles() if p in PROFILE_LABELS]
    profile = st.radio("Data", profiles, format_func=lambda v: PROFILE_LABELS.get(v, v), horizontal=True,
                       label_visibility="collapsed", key="mu_profile")
    meta, _, models = cached_artifacts(profile)
    roles = meta.get("roles", {})
    batters = sorted(p for p, r in roles.items() if r.get("bat_balls", 0) >= 30)
    bowlers = sorted(p for p, r in roles.items() if r.get("bowl_balls", 0) >= 30)

    section("Matchup")
    cols = st.columns(2)
    batter = cols[0].selectbox("Batter", batters, index=batters.index("V Kohli") if "V Kohli" in batters else 0, key="mu_bat")
    bowler = cols[1].selectbox("Bowler", bowlers, index=bowlers.index("JJ Bumrah") if "JJ Bumrah" in bowlers else 0, key="mu_bowl")
    cols = st.columns([1.4, 1, 1.2])
    phase = cols[0].radio("Phase", ["powerplay", "middle", "death"], format_func=lambda v: PHASE_LABELS[v], horizontal=True, key="mu_phase")
    innings = cols[1].radio("Innings", [1, 2], format_func=lambda v: "First" if v == 1 else "Chase", horizontal=True, key="mu_inn")
    era_value = cols[2].selectbox("Era", era_options(meta), format_func=lambda v: era_label(v, meta), key="mu_era")
    venues = meta.get("venues", [])
    venue = st.selectbox("Venue", venues, index=venues.index("Wankhede Stadium") if "Wankhede Stadium" in venues else 0, key="mu_venue")
    era = era_settings(era_value, meta)

    p = matchup_distribution(meta, models, batter, bowler, phase, era, venue, innings)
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
        s = summarise_outcomes(matchup_distribution(meta, models, batter, bowler, phase_name, era, venue, innings))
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
            "no_era_model": "Shipped",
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
        extremes = (match_level.get("no_era_model") or {}).get("extremes")
        if extremes:
            st.markdown("#### Big totals")
            render_sheet(pd.DataFrame([
                {"First innings": f"{t}+", "Expected matches": f"{v['expected']:.1f}", "Actual matches": v["actual"]}
                for t, v in extremes.items()
            ]))
            st.caption("Expected: the sum over matches of the simulated chance of reaching the total.")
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
                if group.empty:
                    continue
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
# shell
# ---------------------------------------------------------------------------

with st.container(key="metalbg"):
    st.iframe(liquid_metal_html(), height=10)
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
