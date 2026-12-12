"""Batched match engine.

Every simulation of a match advances ball by ball in lockstep, so the outcome
model is called once per ball for all live simulations instead of once per
ball per simulation. Each simulation draws from its own random stream, seeded
from (seed, innings), which makes any single simulation exactly replayable:
running seed s alone reproduces simulation s of a batch.

The engine also carries everything the user can control:

- rules: match length, Impact Player substitution, super over
- era: scoring environment and Impact Player era fed to the model
- conditions: pitch, dew, boundary size
- tactics: batting intent per phase, manual bowling plans
- players: form per player, batting order, bowling pool
- situations: start the chase from any score, wickets and balls
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from data_pipeline import (
    OUTCOMES,
    PACE_KINDS,
    SPIN_KINDS,
    canonicalize_team,
    canonicalize_venue,
    load_player_styles,
)
from probability import calibrated_blend, empirical_array, normalize_array
from simulator import (
    DEFAULT_DISMISSAL_PROBABILITIES,
    BowlingAllocator,
    apply_batting_position,
    apply_player_matchup,
    apply_simulation_calibration,
    bowling_quota,
    phase_for_over,
)

IDX = {outcome: index for index, outcome in enumerate(OUTCOMES)}
N_OUT = len(OUTCOMES)
LEGAL = np.array([o not in {"WD", "NB"} for o in OUTCOMES])
RUN_SHAPE = {"0": -0.65, "1": 0.35, "2": 0.75, "3": 0.75, "4": 1.15, "6": 1.40}
PHASES = ["powerplay", "middle", "death"]

PITCHES = ["balanced", "flat", "green", "dry", "slow"]
BOUNDARIES = ["normal", "short", "long"]


@dataclass
class TeamPlan:
    name: str
    xi: List[str]
    bowlers: List[str]
    impact_in: Optional[str] = None
    impact_out: Optional[str] = None
    impact_bat_at: Optional[int] = None
    # "break": swap at the innings break; "start": the substitute plays the whole
    # match in place of the replaced player (covers a mid-innings batting swap).
    impact_when: str = "break"
    impact_bowls: bool = False
    form: Dict[str, float] = field(default_factory=dict)
    intent: tuple = (0.0, 0.0, 0.0)
    bowling_plan: Dict[int, str] = field(default_factory=dict)


@dataclass
class Conditions:
    venue: str = "Unknown"
    toss_winner: str = ""
    toss_decision: str = "bat"
    overs: int = 20
    impact_rule: bool = True
    impact_era: int = 1
    env_rpo: float = 9.6
    pitch: str = "balanced"
    dew: bool = False
    boundaries: str = "normal"
    super_over: bool = True
    # Optional chase situation: {"target", "runs", "wickets", "balls"}.
    situation: Optional[dict] = None
    # Ground effect chosen by the user; None keeps the tuned strength.
    venue_strength: Optional[float] = None


@dataclass
class Side:
    """One team's role in one innings, after any Impact Player swap."""

    name: str
    order: List[str]
    pool: List[str]
    fielders: List[str]
    form: Dict[str, float]
    intent: tuple
    plan: Dict[int, str]


def lineups(team: TeamPlan, bats_first: bool, impact_rule: bool) -> tuple[Side, Side]:
    """Return (batting side, bowling side) views of a team for its two innings.

    The Impact Player swap happens at the innings break: a team batting first
    brings its substitute on to bowl; a team chasing brings its substitute on
    to bat, at the chosen position.
    """
    order = list(team.xi)
    pool = list(team.bowlers)
    fielders = list(team.xi)
    swap = (
        impact_rule
        and team.impact_in
        and team.impact_out
        and team.impact_out in team.xi
        and team.impact_in not in team.xi
    )
    batting = Side(team.name, order, pool, fielders, team.form, team.intent, team.bowling_plan)
    bowling = Side(team.name, order, pool, fielders, team.form, team.intent, team.bowling_plan)
    if not swap:
        return batting, bowling
    sub, out = team.impact_in, team.impact_out
    swapped_fielders = [sub if p == out else p for p in fielders]
    if team.impact_when == "start":
        slot = team.impact_bat_at or (order.index(out) + 1)
        remaining = [p for p in order if p != out]
        slot = int(np.clip(slot, 1, len(remaining) + 1))
        new_order = remaining[: slot - 1] + [sub] + remaining[slot - 1:]
        new_pool = [p for p in pool if p != out]
        if (team.impact_bowls or sub in team.bowlers) and sub not in new_pool:
            new_pool.append(sub)
        side = Side(team.name, new_order, new_pool, swapped_fielders, team.form, team.intent, team.bowling_plan)
        return side, side
    if bats_first:
        # Team bowls second: the substitute joins the attack.
        swapped_pool = [p for p in pool if p != out]
        if sub not in swapped_pool:
            swapped_pool.append(sub)
        bowling = Side(team.name, order, swapped_pool, swapped_fielders, team.form, team.intent, team.bowling_plan)
    else:
        # Team bats second: the substitute takes a place in the order.
        slot = team.impact_bat_at or (order.index(out) + 1)
        remaining = [p for p in order if p != out]
        slot = int(np.clip(slot, 1, len(remaining) + 1))
        new_order = remaining[: slot - 1] + [sub] + remaining[slot - 1:]
        batting = Side(team.name, new_order, pool, swapped_fielders, team.form, team.intent, team.bowling_plan)
    return batting, bowling


def known_players(models: dict, meta: dict) -> set:
    """Players whose identity the outcome model learned (it may have been trained
    on other leagues too). Falls back to the IPL player list."""
    known: set = set()
    for model in models.values():
        maps = getattr(model, "category_maps", None)
        features = getattr(model, "categorical_features", None)
        if not maps or not features:
            continue
        for feature in ("batter", "bowler"):
            if feature in features:
                known.update(maps[features.index(feature)][0].keys())
        break
    # IPL players are always known: their identity also enters through the
    # empirical priors, even when too rare for the model's own encoder.
    roles = meta.get("roles", {})
    known |= {p for p in meta.get("players", []) if not roles.get(p, {}).get("scouted")}
    return known


def player_style(name: str, meta: dict) -> dict:
    record = meta.get("roles", {}).get(name, {})
    styles = load_player_styles()
    base = styles.get(name, {})
    hand = record.get("batting_hand") or meta.get("styles", {}).get(name, {}).get("hand") or base.get("hand") or "unknown"
    kind = record.get("bowling_kind") or meta.get("styles", {}).get(name, {}).get("kind") or base.get("kind") or "unknown"
    return {"hand": hand, "kind": kind}


DEFAULT_STRENGTHS = {
    "season_shape": 0.0,
    "matchup": 1.0,
    "position": 1.0,
    "chase": 1.0,
    "style": 1.0,
    "head_to_head": 1.0,
    "environment": 0.0,
    "venue": 0.0,
}
# Layers with fixed strength 1: not learnable from history.
FIXED_LAYERS = ["unknown_player", "era_shift", "class_bias", "sim_calibration"]
TUNABLE_LAYERS = list(DEFAULT_STRENGTHS)
# Exponent on the run-shape multiplier that makes expected runs scale
# roughly in proportion to the run-rate ratio (calibrated numerically).
ERA_SHIFT_EXPONENT = 1.25


def season_shape_log(meta: dict) -> np.ndarray:
    """Log ratio of the latest season's outcome mix to the profile's mix.

    Captures shifts the run rate alone misses (more sixes, fewer twos)."""
    seasons = meta.get("season_freq") or {}
    reference = meta.get("reference_freq") or {}
    if not seasons or not reference:
        return np.zeros(N_OUT)
    latest = seasons[max(seasons, key=int)]
    values = np.log(
        np.array([max(1e-5, float(latest.get(o, 0.0))) / max(1e-5, float(reference.get(o, 0.0))) for o in OUTCOMES])
    )
    return values - values.mean()


def forecast_rpo(meta: dict) -> float:
    """Latest season's run rate: the environment a next-season match expects."""
    environment = meta.get("season_environment", {})
    if not environment:
        return 0.0
    latest = max(environment, key=int)
    return float(environment[latest]["rpo"])


def layer_strengths(meta: dict) -> Dict[str, float]:
    strengths = dict(DEFAULT_STRENGTHS)
    strengths["matchup"] = float(meta.get("matchup_adjustment_strength", 1.0))
    strengths["position"] = float(meta.get("batting_position_adjustment_strength", 1.0))
    strengths.update({k: float(v) for k, v in (meta.get("layer_strengths") or {}).items()})
    for layer in FIXED_LAYERS:
        strengths[layer] = 1.0
    return strengths


def _shape(run_multiplier: float, wicket_multiplier: float) -> np.ndarray:
    factor = np.ones(N_OUT)
    for outcome, power in RUN_SHAPE.items():
        factor[IDX[outcome]] = run_multiplier ** power
    factor[IDX["W"]] = wicket_multiplier
    return factor


class Context:
    """Per-match caches: styles, factor vectors and empirical priors."""

    def __init__(self, models: dict, meta: dict, model_name: str, conditions: Conditions):
        self.models = models
        self.meta = meta
        self.model_name = model_name
        self.cond = conditions
        self.priors = models.get("baseline_prior", {})
        self.venue = canonicalize_venue(conditions.venue)
        self._styles: Dict[str, dict] = {}
        self._unit_meta = dict(
            meta,
            matchup_adjustment_strength=1.0,
            batting_position_adjustment_strength=1.0,
        )
        self.strengths = layer_strengths(meta)
        if conditions.venue_strength is not None:
            self.strengths["venue"] = float(conditions.venue_strength)
        self.non_striker_run_out = float(meta.get("run_out_non_striker_share", 0.475))
        self.known_players = known_players(models, meta)
        self._factor: Dict[tuple, np.ndarray] = {}
        self._empirical: Dict[tuple, np.ndarray] = {}
        self.extra_tables = {}
        for outcome in ["WD", "NB", "LB", "B"]:
            values = self.priors.get("extra_runs", {}).get(outcome, {"1": 1.0})
            if not isinstance(values, dict) or not values:
                values = {"1": 1.0}
            runs = np.array([int(v) for v in values], dtype=int)
            probs = normalize_array([values[str(v)] for v in runs])
            limit = 7 if outcome in {"WD", "NB"} else 4
            self.extra_tables[outcome] = (np.clip(runs, 1, limit), np.cumsum(probs))
        configured = meta.get("dismissal_probabilities", {}) or DEFAULT_DISMISSAL_PROBABILITIES
        kinds = list(DEFAULT_DISMISSAL_PROBABILITIES)
        self.dismissal_kinds = kinds
        self.dismissal_cum = np.cumsum(
            normalize_array([max(0.0, float(configured.get(k, 0.0))) for k in kinds])
        )
        calibration = meta.get("model_calibration", {}).get(model_name, {})
        self.model_weight = float(calibration.get("model_weight", 0.70))
        self.temperature = float(calibration.get("temperature", 1.0))
        self.members = []
        if model_name == "calibrated_blend":
            members = calibration.get("members", [])
            weights = calibration.get("member_weights", [])
            self.members = [(n, float(w)) for n, w in zip(members, weights) if n in models]
            if not self.members:
                preferred = [n for n in ("xgboost", "sgd_logistic") if n in models]
                self.members = [(n, 1.0 / len(preferred)) for n in preferred]
        elif model_name in models and model_name != "baseline_prior":
            self.members = [(model_name, 1.0)]
        threads = max(1, min(4, os.cpu_count() or 1))
        for name, _ in self.members:
            inner = getattr(getattr(models[name], "estimator", None), "estimator", None)
            if inner is not None and hasattr(inner, "set_params") and "n_jobs" in inner.get_params():
                inner.set_params(n_jobs=threads)

    def layer_logs(self, batter: str, bowler: str, position: int, innings: int) -> Dict[str, np.ndarray]:
        """Log multipliers of each learned layer at strength 1.

        Every layer is multiplicative on outcome probabilities, so a layer at
        strength s contributes s times its log multiplier. Strengths are tuned
        on a season the models did not see (tune_layers.py).
        """
        unit = self._unit_meta
        uniform = {o: 1.0 / N_OUT for o in OUTCOMES}

        def as_log(probabilities: dict) -> np.ndarray:
            values = np.log(np.array([probabilities[o] for o in OUTCOMES]) * N_OUT)
            return values - values.mean()

        batter_part = as_log(apply_player_matchup(uniform, batter, "\u2205", unit))
        bowler_part = as_log(apply_player_matchup(uniform, "\u2205", bowler, unit))
        batter_known = batter in self.known_players
        bowler_known = bowler in self.known_players
        logs = {
            # Players the outcome model knows: tuned (their identity is
            # already in the model, so this mostly double-counts).
            "matchup": batter_part * batter_known + bowler_part * bowler_known,
            # Players the model has never seen (scouted, world, manual): their
            # role profile is the only source of skill, so always applied.
            "unknown_player": batter_part * (not batter_known) + bowler_part * (not bowler_known),
            "position": as_log(apply_batting_position(uniform, batter, position, unit)),
            "chase": as_log(apply_simulation_calibration(uniform, innings, unit)),
        }
        kind = self.style(bowler)["kind"]
        hand = self.style(batter)["hand"]
        matchups = self.meta.get("style_matchups", {})
        style = np.zeros(N_OUT)
        batter_vs = matchups.get("batters", {}).get(batter, {}).get(kind)
        if batter_vs:
            style += np.log(_shape(float(batter_vs[0]), float(batter_vs[1])))
        bowler_vs = matchups.get("bowlers", {}).get(bowler, {}).get(hand)
        if bowler_vs:
            style += np.log(_shape(float(bowler_vs[0]), float(bowler_vs[1])))
        logs["style"] = style
        pair = self.meta.get("head_to_head", {}).get(f"{batter}||{bowler}")
        logs["head_to_head"] = np.log(_shape(float(pair[0]), float(pair[1]))) if pair else np.zeros(N_OUT)
        reference = float(self.meta.get("reference_rpo", 0.0) or 0.0)
        forecast = forecast_rpo(self.meta)
        if reference > 0 and forecast > 0:
            # Tuned: how far next season's environment sits from the profile's.
            logs["environment"] = np.log(_shape(forecast / reference, 1.0))
        else:
            logs["environment"] = np.zeros(N_OUT)
        logs["season_shape"] = season_shape_log(self.meta)
        logs["venue"] = self.venue_log(self.venue)
        # Simulation-level calibration: multipliers set so simulated innings
        # match real fours, sixes and wickets on a held-out season.
        sim_cal = self.meta.get("sim_calibration") or {}
        logs["sim_calibration"] = np.log(np.array([float(sim_cal.get(o, 1.0)) for o in OUTCOMES]))
        bias = self.meta.get("class_bias") or {}
        logs["class_bias"] = np.log(np.array([float(bias.get(o, 1.0)) for o in OUTCOMES]))
        if forecast > 0:
            # User's era choice relative to the forecast, at full strength:
            # a run rate 10% higher yields about 10% more runs.
            ratio = float(self.cond.env_rpo) / forecast
            logs["era_shift"] = np.log(_shape(ratio ** ERA_SHIFT_EXPONENT, 1.0))
        else:
            logs["era_shift"] = np.zeros(N_OUT)
        return logs

    def venue_log(self, venue: str) -> np.ndarray:
        """How the ground plays beyond the model: observed v predicted outcome
        rates there over recent seasons, shrunk (venue_effects.py)."""
        effect = (self.meta.get("venue_effects") or {}).get(venue)
        if not effect:
            return np.zeros(N_OUT)
        return np.array([float(effect.get(o, 0.0)) for o in OUTCOMES])

    def form(self, name: str, key: str) -> float:
        return float(self.meta.get("form", {}).get(name, {}).get(key, np.nan))

    def style(self, name: str) -> dict:
        if name not in self._styles:
            self._styles[name] = player_style(name, self.meta)
        return self._styles[name]

    # -- probabilities ----------------------------------------------------
    def empirical(self, batter, bowler, phase, innings, batting_team, bowling_team) -> np.ndarray:
        key = (batter, bowler, phase, innings, batting_team, bowling_team)
        cached = self._empirical.get(key)
        if cached is None:
            cached = empirical_array(
                self.priors,
                batter=batter,
                bowler=bowler,
                phase=phase,
                innings=innings,
                venue=self.venue,
                batting_team=batting_team,
                bowling_team=bowling_team,
            )
            self._empirical[key] = cached
        return cached

    def model_probabilities(self, frame: pd.DataFrame, empirical: np.ndarray) -> np.ndarray:
        if not self.members:
            return empirical
        total = sum(w for _, w in self.members)
        blended = np.zeros((len(frame), N_OUT))
        for name, weight in self.members:
            model = self.models[name]
            raw = np.asarray(model.predict_proba(frame), dtype=float)
            classes = [str(c) for c in getattr(model, "classes_", OUTCOMES)]
            aligned = np.full((len(frame), N_OUT), 1e-12)
            for index, outcome in enumerate(classes):
                if outcome in IDX:
                    aligned[:, IDX[outcome]] = raw[:, index]
            blended += (weight / total) * normalize_array(aligned)
        return calibrated_blend(
            blended,
            empirical,
            model_weight=self.model_weight,
            temperature=self.temperature,
        )

    # -- multiplicative adjustments ---------------------------------------
    def factor(
        self,
        batter: str,
        bowler: str,
        phase: str,
        position: int,
        innings: int,
        batting: Side,
        bowling: Side,
    ) -> np.ndarray:
        key = (batter, bowler, phase, position, innings, batting.name)
        cached = self._factor.get(key)
        if cached is not None:
            return cached
        logs = self.layer_logs(batter, bowler, position, innings)
        total = np.zeros(N_OUT)
        for name, values in logs.items():
            total += self.strengths.get(name, 1.0) * values
        factor = np.exp(total)
        kind = self.style(bowler)["kind"]

        # Form: one value per player, -3 (poor) to +3 (hot).
        bat_form = float(batting.form.get(batter, 0.0))
        bowl_form = float(bowling.form.get(bowler, 0.0))
        if bat_form:
            factor *= _shape(1.0 + 0.045 * bat_form, max(0.5, 1.0 - 0.06 * bat_form))
        if bowl_form:
            factor *= _shape(max(0.5, 1.0 - 0.04 * bowl_form), 1.0 + 0.06 * bowl_form)

        # Conditions.
        cond = self.cond
        pace = kind in PACE_KINDS
        spin = kind in SPIN_KINDS
        if cond.pitch == "flat":
            factor *= _shape(1.07, 0.92)
        elif cond.pitch == "green":
            factor *= _shape(0.94, 1.16) if pace else _shape(1.01, 0.96) if spin else _shape(0.97, 1.06)
        elif cond.pitch == "dry":
            factor *= _shape(0.92, 1.16) if spin else _shape(1.02, 0.97) if pace else _shape(0.97, 1.06)
        elif cond.pitch == "slow":
            factor *= _shape(0.94, 1.03)
        if cond.dew and innings == 2:
            factor *= _shape(1.06, 0.90) if spin else _shape(1.03, 0.97)
            factor[IDX["WD"]] *= 1.15
        if cond.boundaries == "short":
            factor[IDX["4"]] *= 1.06
            factor[IDX["6"]] *= 1.25
        elif cond.boundaries == "long":
            factor[IDX["4"]] *= 0.97
            factor[IDX["6"]] *= 0.78
            factor[IDX["2"]] *= 1.10

        # Batting intent for the phase, -2 (watchful) to +2 (all-out attack).
        intent = float(batting.intent[PHASES.index(phase)]) if batting.intent else 0.0
        if intent:
            factor[IDX["4"]] *= 1.0 + 0.07 * intent
            factor[IDX["6"]] *= 1.0 + 0.13 * intent
            factor[IDX["0"]] *= 1.0 - 0.04 * intent
            factor[IDX["1"]] *= 1.0 - 0.01 * intent
            factor[IDX["W"]] *= 1.0 + 0.09 * intent
        factor = np.clip(factor, 1e-6, None)
        self._factor[key] = factor
        return factor


@dataclass
class InningsBatch:
    team: str
    opponent: str
    order: List[str]
    pool: List[str]
    runs: np.ndarray
    wickets: np.ndarray
    balls: np.ndarray
    bat_runs: np.ndarray
    bat_balls: np.ndarray
    bat_out: np.ndarray
    bat_4s: np.ndarray
    bat_6s: np.ndarray
    bowl_balls: np.ndarray
    bowl_runs: np.ndarray
    bowl_wkts: np.ndarray
    progression: np.ndarray
    records: Optional[list] = None


def _over_feature(over: int, overs: int) -> int:
    if overs >= 20:
        return over
    return int(min(19, np.floor(over * 20 / max(1, overs))))


def simulate_innings_batch(
    ctx: Context,
    *,
    seeds: np.ndarray,
    innings: int,
    batting: Side,
    bowling: Side,
    target: Optional[np.ndarray] = None,
    overs: int = 20,
    max_wickets: int = 10,
    stream: int = 0,
    start: Optional[dict] = None,
    record: bool = False,
) -> InningsBatch:
    n = len(seeds)
    order = list(batting.order)
    pool = list(bowling.pool)
    P = len(pool)
    B = len(order)
    total_balls = int(overs) * 6
    max_wickets = min(max_wickets, B - 1)
    allocator = BowlingAllocator(pool, ctx.meta, overs=overs)
    quota = bowling_quota(overs)
    pool_index = {name: i for i, name in enumerate(pool)}

    max_steps = total_balls * 3 + 30
    uniforms = np.empty((n, max_steps))
    extras = np.empty((n, max_steps, 3))
    for i, seed in enumerate(seeds):
        rng = np.random.default_rng([int(seed), int(innings), int(stream)])
        uniforms[i] = rng.random(max_steps)
        extras[i] = rng.random((max_steps, 3))

    runs = np.zeros(n, dtype=int)
    wickets = np.zeros(n, dtype=int)
    balls = np.zeros(n, dtype=int)
    legal_in_over = np.zeros(n, dtype=int)
    step = np.zeros(n, dtype=int)
    striker = np.zeros(n, dtype=int)
    non_striker = np.ones(n, dtype=int)
    next_batter = np.full(n, 2, dtype=int)
    bowler = np.full(n, -1, dtype=int)
    prev_bowler = np.full(n, -1, dtype=int)
    free_hit = np.zeros(n, dtype=bool)
    bat_runs = np.zeros((n, B), dtype=int)
    bat_balls = np.zeros((n, B), dtype=int)
    bat_out = np.zeros((n, B), dtype=bool)
    bat_4s = np.zeros((n, B), dtype=int)
    bat_6s = np.zeros((n, B), dtype=int)
    bowl_balls = np.zeros((n, P), dtype=int)
    bowl_runs = np.zeros((n, P), dtype=int)
    bowl_wkts = np.zeros((n, P), dtype=int)
    bowl_wd = np.zeros((n, P), dtype=int)
    bowl_nb = np.zeros((n, P), dtype=int)
    progression = np.zeros((n, int(overs)), dtype=int)
    done = np.zeros(n, dtype=bool)
    targets = None if target is None else np.asarray(target, dtype=int)

    if start:
        start_runs = int(start.get("runs", 0))
        start_wkts = int(min(max_wickets - 1, start.get("wickets", 0)))
        start_balls = int(min(total_balls - 1, start.get("balls", 0)))
        runs[:] = start_runs
        wickets[:] = start_wkts
        balls[:] = start_balls
        striker[:] = start_wkts
        non_striker[:] = start_wkts + 1
        next_batter[:] = start_wkts + 2
        for b_index in range(start_wkts):
            bat_out[:, b_index] = True
        legal_in_over[:] = start_balls % 6
        used: Dict[str, int] = {}
        prev = None
        for over_number in range(start_balls // 6):
            chosen = allocator.choose(over_number, used, prev, bowling.plan.get(over_number))
            used[chosen] = used.get(chosen, 0) + 1
            prev = chosen
            bowl_balls[:, pool_index[chosen]] += 6
        if start_balls % 6:
            chosen = allocator.choose(start_balls // 6, used, prev, bowling.plan.get(start_balls // 6))
            bowler[:] = pool_index[chosen]
            bowl_balls[:, pool_index[chosen]] += start_balls % 6
            prev = chosen
        prev_bowler[:] = pool_index[prev] if prev else -1
        for over_number in range(start_balls // 6):
            progression[:, over_number] = int(round(start_runs * (over_number + 1) / max(1, start_balls // 6)))

    records = [dict(rows=[], fow=[], overs=[], dismissals={}, bowler_reason={}) for _ in range(n)] if record else None
    over_runs = np.zeros(n, dtype=int)
    over_wkts = np.zeros(n, dtype=int)
    extra_seq = np.zeros(n, dtype=int)

    def finished(i: int) -> bool:
        if balls[i] >= total_balls or wickets[i] >= max_wickets:
            return True
        if targets is not None and runs[i] >= targets[i]:
            return True
        return False

    for i in range(n):
        done[i] = finished(i)

    batting_team = canonicalize_team(batting.name)
    bowling_team = canonicalize_team(bowling.name)
    env_rpo = float(ctx.cond.env_rpo)
    impact_era = int(ctx.cond.impact_era)
    toss_decision = ctx.cond.toss_decision

    while not done.all():
        active = np.flatnonzero(~done)
        # Pick a bowler for sims starting a new over.
        for i in active:
            if bowler[i] < 0:
                over_number = balls[i] // 6
                used = {pool[j]: int(bowl_balls[i, j] // 6) for j in range(P)}
                prev = pool[prev_bowler[i]] if prev_bowler[i] >= 0 else None
                chosen = allocator.choose(over_number, used, prev, bowling.plan.get(int(over_number)))
                bowler[i] = pool_index[chosen]
                over_runs[i] = 0
                over_wkts[i] = 0
                extra_seq[i] = 0

        over_numbers = balls[active] // 6
        phases = [phase_for_over(int(o), overs) for o in over_numbers]
        strikers = [order[striker[i]] for i in active]
        bowlers_now = [pool[bowler[i]] for i in active]
        balls_bowled = balls[active]
        team_runs = runs[active]
        striker_runs = bat_runs[active, striker[active]]
        striker_balls = bat_balls[active, striker[active]]
        if targets is not None:
            tgt = targets[active]
            required = np.maximum(0, tgt - team_runs)
            remaining = np.maximum(1, total_balls - balls_bowled)
            required_rate = 6.0 * required / remaining
        else:
            tgt = np.zeros(len(active), dtype=int)
            required = np.zeros(len(active), dtype=int)
            required_rate = np.zeros(len(active))
        current_rate = np.where(balls_bowled > 0, 6.0 * team_runs / np.maximum(1, balls_bowled), 0.0)
        frame = pd.DataFrame(
            {
                "innings": np.full(len(active), innings),
                "over": [_over_feature(int(o), overs) for o in over_numbers],
                "legal_ball": legal_in_over[active] + 1,
                "balls_bowled": balls_bowled,
                "balls_remaining": total_balls - balls_bowled,
                "team_runs": team_runs,
                "team_wicket": wickets[active],
                "wickets_remaining": 10 - wickets[active],
                "current_run_rate": current_rate,
                "batter_runs": striker_runs,
                "batter_balls": striker_balls,
                "batter_strike_rate": np.where(striker_balls > 0, 100.0 * striker_runs / np.maximum(1, striker_balls), 0.0),
                "target": tgt,
                "runs_required": required,
                "required_run_rate": required_rate,
                "rate_pressure": np.where(innings == 2, required_rate - current_rate, 0.0),
                "bat_pos": striker[active] + 1,
                "impact_era": np.full(len(active), impact_era),
                "env_rpo": np.full(len(active), env_rpo),
                "phase": phases,
                "batting_team": batting_team,
                "bowling_team": bowling_team,
                "batter": strikers,
                "bowler": bowlers_now,
                "venue": ctx.venue,
                "toss_decision": toss_decision,
                "batter_hand": [ctx.style(b)["hand"] for b in strikers],
                "bowler_kind": [ctx.style(b)["kind"] for b in bowlers_now],
                "league": "ipl",
                "batter_form_sr": [ctx.form(b, "batter_form_sr") for b in strikers],
                "batter_form_out": [ctx.form(b, "batter_form_out") for b in strikers],
                "bowler_form_econ": [ctx.form(b, "bowler_form_econ") for b in bowlers_now],
                "bowler_form_wkt": [ctx.form(b, "bowler_form_wkt") for b in bowlers_now],
            }
        )
        empirical = np.vstack(
            [
                ctx.empirical(b, w, ph, innings, batting_team, bowling_team)
                for b, w, ph in zip(strikers, bowlers_now, phases)
            ]
        )
        probs = ctx.model_probabilities(frame, empirical)
        factors = np.vstack(
            [
                ctx.factor(b, w, ph, int(striker[i]) + 1, innings, batting, bowling)
                for b, w, ph, i in zip(strikers, bowlers_now, phases, active)
            ]
        )
        probs = normalize_array(probs * factors)
        cumulative = np.cumsum(probs, axis=1)

        for row, i in enumerate(active):
            u = uniforms[i, step[i]]
            e = extras[i, step[i]]
            step[i] += 1
            outcome = OUTCOMES[min(N_OUT - 1, int(np.searchsorted(cumulative[row], u * cumulative[row, -1])))]
            if outcome == "W" and free_hit[i]:
                outcome = "1" if e[0] < 0.45 else "0"
            s_idx = striker[i]
            b_idx = bowler[i]
            current_over = int(balls[i] // 6)
            batter_name = order[s_idx]
            bowler_name = pool[b_idx]
            wicket = False
            extra_type = ""
            if outcome in {"0", "1", "2", "3", "4", "6"}:
                total = batter_runs = int(outcome)
                legal = True
            elif outcome == "W":
                total = batter_runs = 0
                legal = True
                wicket = True
            else:
                values, cum = ctx.extra_tables[outcome]
                extra_runs = int(values[min(len(values) - 1, int(np.searchsorted(cum, e[0] * cum[-1])))])
                if outcome in {"WD", "NB"}:
                    legal = False
                    total = extra_runs
                    batter_runs = max(0, extra_runs - 1) if outcome == "NB" else 0
                    extra_type = "wides" if outcome == "WD" else "noballs"
                else:
                    legal = True
                    total = extra_runs
                    batter_runs = 0
                    extra_type = "legbyes" if outcome == "LB" else "byes"
            if legal and free_hit[i]:
                free_hit[i] = False
            if outcome == "NB":
                free_hit[i] = True

            runs[i] += total
            over_runs[i] += total
            if extra_type not in {"legbyes", "byes"}:
                bowl_runs[i, b_idx] += total
            if outcome == "WD":
                bowl_wd[i, b_idx] += 1
            elif outcome == "NB":
                bowl_nb[i, b_idx] += 1
            if batter_runs:
                bat_runs[i, s_idx] += batter_runs
                if batter_runs == 4:
                    bat_4s[i, s_idx] += 1
                elif batter_runs == 6:
                    bat_6s[i, s_idx] += 1
            if legal:
                bat_balls[i, s_idx] += 1
                bowl_balls[i, b_idx] += 1
                balls[i] += 1
                legal_in_over[i] += 1

            dismissal = None
            if wicket:
                wickets[i] += 1
                over_wkts[i] += 1
                bat_out[i, s_idx] = True
                kind = ctx.dismissal_kinds[
                    min(len(ctx.dismissal_kinds) - 1, int(np.searchsorted(ctx.dismissal_cum, e[1])))
                ]
                if kind != "run_out":
                    bowl_wkts[i, b_idx] += 1
                out_name = batter_name
                if kind == "run_out" and e[0] < ctx.non_striker_run_out:
                    # About half of run-outs dismiss the non-striker: the
                    # striker stays in and the new batter replaces the other end.
                    bat_out[i, s_idx] = False
                    out_index = non_striker[i]
                    bat_out[i, out_index] = True
                    out_name = order[out_index]
                    non_striker[i], striker[i] = striker[i], out_index
                if record:
                    dismissal = _dismissal_text(ctx, kind, bowler_name, bowling.fielders, e[2])
                    records[i]["dismissals"][out_name] = dismissal["text"]
                    records[i]["fow"].append(
                        {
                            "wicket": int(wickets[i]),
                            "score": int(runs[i]),
                            "over": f"{current_over}.{legal_in_over[i]}",
                            "player": out_name,
                        }
                    )
                if wickets[i] < max_wickets and next_batter[i] < B:
                    striker[i] = next_batter[i]
                    next_batter[i] += 1

            if record:
                over_index = current_over
                if legal:
                    label = f"{over_index}.{legal_in_over[i]}"
                else:
                    extra_seq[i] += 1
                    suffix = "wd" if outcome == "WD" else "nb"
                    label = f"{over_index}.{legal_in_over[i] + 1}{suffix}{extra_seq[i]}"
                p_row = probs[row]
                records[i]["rows"].append(
                    {
                        "ball": label,
                        "over": over_index,
                        "legal_ball_in_over": int(legal_in_over[i]),
                        "phase": phase_for_over(over_index, overs),
                        "bowler": bowler_name,
                        "batter": batter_name,
                        "outcome": outcome,
                        "runs": int(total),
                        "batter_runs": int(batter_runs),
                        "extras": int(max(0, total - batter_runs)),
                        "extra_type": extra_type,
                        "wicket": bool(wicket),
                        "dismissal_kind": dismissal["kind"] if dismissal else "",
                        "dismissal": dismissal["text"] if dismissal else "",
                        "fielder": dismissal["fielder"] if dismissal else "",
                        "score": int(runs[i]),
                        "wickets": int(wickets[i]),
                        "p_wicket": round(float(p_row[IDX["W"]]), 4),
                        "p_boundary": round(float(p_row[IDX["4"]] + p_row[IDX["6"]]), 4),
                        "p_six": round(float(p_row[IDX["6"]]), 4),
                        "bat_pos": int(s_idx) + 1,
                        "team_runs_before": int(runs[i] - total),
                        "wickets_before": int(wickets[i] - (1 if wicket else 0)),
                        "p_extra": round(float(p_row[IDX["WD"]] + p_row[IDX["NB"]] + p_row[IDX["LB"]] + p_row[IDX["B"]]), 4),
                        "bowler_reason": "",
                        "commentary": "",
                    }
                )

            strike_runs = max(0, total - 1) if outcome == "WD" else (batter_runs if outcome == "NB" else total)
            if strike_runs % 2 == 1:
                striker[i], non_striker[i] = non_striker[i], striker[i]
            if legal_in_over[i] == 6:
                over_done = balls[i] // 6 - 1
                progression[i, over_done] = runs[i]
                if record:
                    records[i]["overs"].append(
                        {
                            "over": int(over_done + 1),
                            "bowler": bowler_name,
                            "runs": int(over_runs[i]),
                            "wickets": int(over_wkts[i]),
                            "score": f"{runs[i]}/{wickets[i]}",
                        }
                    )
                striker[i], non_striker[i] = non_striker[i], striker[i]
                prev_bowler[i] = b_idx
                bowler[i] = -1
                legal_in_over[i] = 0
            if finished(i) or step[i] >= max_steps:
                done[i] = True
                last = balls[i] // 6
                progression[i, last:] = runs[i]

    return InningsBatch(
        team=batting.name,
        opponent=bowling.name,
        order=order,
        pool=pool,
        runs=runs,
        wickets=wickets,
        balls=balls,
        bat_runs=bat_runs,
        bat_balls=bat_balls,
        bat_out=bat_out,
        bat_4s=bat_4s,
        bat_6s=bat_6s,
        bowl_balls=bowl_balls,
        bowl_runs=bowl_runs,
        bowl_wkts=bowl_wkts,
        progression=progression,
        records=(
            [
                dict(
                    rec,
                    wd=bowl_wd[i].tolist(),
                    nb=bowl_nb[i].tolist(),
                    used=sorted(
                        set(range(min(B, int(next_batter[i]))))
                    ),
                )
                for i, rec in enumerate(records)
            ]
            if record
            else None
        ),
    )


def _dismissal_text(ctx: Context, kind: str, bowler: str, fielders: List[str], u: float) -> dict:
    candidates = [p for p in fielders if p != bowler]
    metric = {"caught": "catches", "stumped": "stumpings", "run_out": "run_outs"}.get(kind)
    fielder = ""
    if metric and candidates:
        stats = ctx.meta.get("fielding", {})
        weights = np.array([max(0.0, float(stats.get(p, {}).get(metric, 0.0))) for p in candidates])
        if weights.sum() <= 0:
            weights = np.ones(len(candidates))
        else:
            weights += max(0.25, float(np.median(weights[weights > 0])) * 0.10)
        cumulative = np.cumsum(weights / weights.sum())
        fielder = candidates[min(len(candidates) - 1, int(np.searchsorted(cumulative, u)))]
    if kind == "caught":
        if fielder:
            return {"kind": kind, "text": f"c {fielder} b {bowler}", "fielder": fielder}
        return {"kind": "caught_and_bowled", "text": f"c & b {bowler}", "fielder": bowler}
    if kind == "caught_and_bowled":
        return {"kind": kind, "text": f"c & b {bowler}", "fielder": bowler}
    if kind == "bowled":
        return {"kind": kind, "text": f"b {bowler}", "fielder": ""}
    if kind == "lbw":
        return {"kind": kind, "text": f"lbw b {bowler}", "fielder": ""}
    if kind == "stumped":
        return {"kind": kind, "text": f"st {fielder} b {bowler}" if fielder else f"st b {bowler}", "fielder": fielder}
    if kind == "run_out":
        return {"kind": kind, "text": f"run out ({fielder})" if fielder else "run out", "fielder": fielder}
    return {"kind": kind, "text": f"hit wicket b {bowler}", "fielder": ""}


def _overs_text(balls: int) -> str:
    return f"{balls // 6}.{balls % 6}"


def innings_result(batch: InningsBatch, i: int, target: Optional[int], overs: int, max_wickets: int = 10) -> dict:
    """Legacy single-innings dict (scorecards, ball log) for simulation i."""
    record = batch.records[i]
    batting_rows = []
    for index, player in enumerate(batch.order):
        faced = int(batch.bat_balls[i, index])
        scored = int(batch.bat_runs[i, index])
        out = bool(batch.bat_out[i, index])
        appeared = index in record["used"] or faced or scored or out
        if not appeared:
            continue
        batting_rows.append(
            {
                "Batter": player,
                "Dismissal": record["dismissals"].get(player, "not out") if out else "not out",
                "R": scored,
                "B": faced,
                "4s": int(batch.bat_4s[i, index]),
                "6s": int(batch.bat_6s[i, index]),
                "SR": round(100 * scored / faced, 1) if faced else 0.0,
            }
        )
    bowling_rows = []
    for index, player in enumerate(batch.pool):
        bowled = int(batch.bowl_balls[i, index])
        conceded = int(batch.bowl_runs[i, index])
        if not bowled and not conceded:
            continue
        bowling_rows.append(
            {
                "Bowler": player,
                "O": _overs_text(bowled),
                "R": conceded,
                "W": int(batch.bowl_wkts[i, index]),
                "WD": int(record["wd"][index]),
                "NB": int(record["nb"][index]),
                "Econ": round(6 * conceded / bowled, 2) if bowled else 0.0,
            }
        )
    runs = int(batch.runs[i])
    wickets = int(batch.wickets[i])
    balls = int(batch.balls[i])
    if target is not None and runs >= target:
        end_reason = "target reached"
    elif wickets >= max_wickets:
        end_reason = "all out"
    else:
        end_reason = f"{overs} overs completed"
    quota_balls = bowling_quota(overs) * 6
    return {
        "team": batch.team,
        "runs": runs,
        "wickets": wickets,
        "overs": _overs_text(balls),
        "end_reason": end_reason,
        "batting_card": pd.DataFrame(batting_rows),
        "bowling_card": pd.DataFrame(bowling_rows),
        "fall_of_wickets": pd.DataFrame(record["fow"]),
        "ball_by_ball": pd.DataFrame(record["rows"]),
        "over_summary": pd.DataFrame(record["overs"]),
        "rules": {
            "no_bowler_over_4": bool((batch.bowl_balls[i] <= quota_balls).all()),
            "legal_balls_max_120": balls <= overs * 6,
            "wickets_max_10": wickets <= 10,
        },
        "bowling_options": list(batch.pool),
        "batting_order": list(batch.order),
        "total_balls": overs * 6,
    }


@dataclass
class MatchBatch:
    first: InningsBatch
    second: InningsBatch
    winner: List[str]
    margin: List[str]
    super_over: np.ndarray
    seeds: np.ndarray
    first_team: TeamPlan
    second_team: TeamPlan
    targets: np.ndarray


def _super_over_side(side: Side, ctx: Context, batting: bool) -> Side:
    roles = ctx.meta.get("roles", {})
    if batting:
        ranked = sorted(side.order, key=lambda p: float(roles.get(p, {}).get("batting_score", -9)), reverse=True)
        return Side(side.name, ranked[:3], side.pool, side.fielders, side.form, (1.5, 1.5, 1.5), {})
    ranked = sorted(
        side.pool,
        key=lambda p: float(roles.get(p, {}).get("bowling_phases", {}).get("death", {}).get("selection_score", -9)),
        reverse=True,
    )
    return Side(side.name, side.order, ranked[:1], side.fielders, side.form, side.intent, {})


def simulate_match_batch(
    team_a: TeamPlan,
    team_b: TeamPlan,
    models: dict,
    meta: dict,
    model_name: str,
    conditions: Conditions,
    seeds,
    record: bool = False,
) -> MatchBatch:
    seeds = np.asarray(list(seeds), dtype=np.int64)
    ctx = Context(models, meta, model_name, conditions)
    if conditions.toss_decision == "bat":
        first_plan = team_a if conditions.toss_winner == team_a.name else team_b
    else:
        first_plan = team_b if conditions.toss_winner == team_a.name else team_a
    second_plan = team_b if first_plan is team_a else team_a
    first_bat, first_bowl = lineups(first_plan, True, conditions.impact_rule)
    second_bat, second_bowl = lineups(second_plan, False, conditions.impact_rule)
    overs = int(conditions.overs)
    situation = conditions.situation

    if situation:
        # Chase from a given state: the first innings is fixed at target - 1.
        target_value = int(situation["target"])
        first = _fixed_innings(first_bat, second_bowl, len(seeds), target_value - 1, overs)
        targets = np.full(len(seeds), target_value)
        start = {k: situation.get(k, 0) for k in ("runs", "wickets", "balls")}
    else:
        first = simulate_innings_batch(
            ctx,
            seeds=seeds,
            innings=1,
            batting=first_bat,
            bowling=second_bowl,
            overs=overs,
            record=record,
        )
        targets = first.runs + 1
        start = None
    second = simulate_innings_batch(
        ctx,
        seeds=seeds,
        innings=2,
        batting=second_bat,
        bowling=first_bowl,
        target=targets,
        overs=overs,
        start=start,
        record=record,
    )

    n = len(seeds)
    winner = [""] * n
    margin = [""] * n
    super_over = np.zeros(n, dtype=bool)
    for i in range(n):
        if second.runs[i] >= targets[i]:
            winner[i] = second_plan.name
            margin[i] = f"by {len(second.order) - 1 - second.wickets[i]} wickets"
        elif second.runs[i] < targets[i] - 1:
            winner[i] = first_plan.name
            margin[i] = f"by {targets[i] - 1 - second.runs[i]} runs"
        else:
            winner[i] = "Tie"
            margin[i] = "scores level"

    tied = np.flatnonzero(np.array([w == "Tie" for w in winner]))
    if conditions.super_over and len(tied):
        remaining = tied
        for round_index in range(3):
            if not len(remaining):
                break
            so_seeds = seeds[remaining]
            # The chasing side bats first in a super over.
            so_first = simulate_innings_batch(
                ctx,
                seeds=so_seeds,
                innings=1,
                batting=_super_over_side(second_bat, ctx, True),
                bowling=_super_over_side(first_bowl, ctx, False),
                overs=1,
                max_wickets=2,
                stream=10 + 2 * round_index,
            )
            so_second = simulate_innings_batch(
                ctx,
                seeds=so_seeds,
                innings=2,
                batting=_super_over_side(first_bat, ctx, True),
                bowling=_super_over_side(second_bowl, ctx, False),
                target=so_first.runs + 1,
                overs=1,
                max_wickets=2,
                stream=11 + 2 * round_index,
            )
            still = []
            for local, i in enumerate(remaining):
                super_over[i] = True
                if so_second.runs[local] > so_first.runs[local]:
                    winner[i] = first_plan.name
                    margin[i] = f"super over ({so_second.runs[local]}–{so_first.runs[local]})"
                elif so_second.runs[local] < so_first.runs[local]:
                    winner[i] = second_plan.name
                    margin[i] = f"super over ({so_first.runs[local]}–{so_second.runs[local]})"
                else:
                    still.append(i)
            remaining = np.array(still, dtype=int)

    return MatchBatch(
        first=first,
        second=second,
        winner=winner,
        margin=margin,
        super_over=super_over,
        seeds=seeds,
        first_team=first_plan,
        second_team=second_plan,
        targets=np.asarray(targets),
    )


def _fixed_innings(batting: Side, bowling: Side, n: int, runs: int, overs: int) -> InningsBatch:
    B, P = len(batting.order), len(bowling.pool)
    return InningsBatch(
        team=batting.name,
        opponent=bowling.name,
        order=list(batting.order),
        pool=list(bowling.pool),
        runs=np.full(n, runs),
        wickets=np.zeros(n, dtype=int),
        balls=np.full(n, overs * 6),
        bat_runs=np.zeros((n, B), dtype=int),
        bat_balls=np.zeros((n, B), dtype=int),
        bat_out=np.zeros((n, B), dtype=bool),
        bat_4s=np.zeros((n, B), dtype=int),
        bat_6s=np.zeros((n, B), dtype=int),
        bowl_balls=np.zeros((n, P), dtype=int),
        bowl_runs=np.zeros((n, P), dtype=int),
        bowl_wkts=np.zeros((n, P), dtype=int),
        progression=np.tile(np.linspace(runs / overs, runs, overs).astype(int), (n, 1)),
        records=None,
    )


# ---------------------------------------------------------------------------
# summaries
# ---------------------------------------------------------------------------

def distribution_frame(batch: MatchBatch) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "sim": np.arange(1, len(batch.seeds) + 1),
            "seed": batch.seeds,
            "winner": batch.winner,
            "margin": batch.margin,
            "first_team": batch.first.team,
            "second_team": batch.second.team,
            "first_runs": batch.first.runs,
            "second_runs": batch.second.runs,
            "first_wickets": batch.first.wickets,
            "second_wickets": batch.second.wickets,
            "first_balls": batch.first.balls,
            "second_balls": batch.second.balls,
            "super_over": batch.super_over,
        }
    )


def player_projections(batch: MatchBatch) -> pd.DataFrame:
    """Per-player outcome distribution across every simulation."""
    rows = []
    for innings in (batch.first, batch.second):
        n = len(innings.runs)
        for index, player in enumerate(innings.order):
            faced = innings.bat_balls[:, index]
            scored = innings.bat_runs[:, index]
            batted = (faced > 0) | innings.bat_out[:, index]
            if not batted.any():
                continue
            rows.append(
                {
                    "Team": innings.team,
                    "Player": player,
                    "kind": "bat",
                    "Batted": float(batted.mean()),
                    "Runs": float(scored.mean()),
                    "Median": float(np.median(scored[batted])) if batted.any() else 0.0,
                    "SR": float(100 * scored.sum() / max(1, faced.sum())),
                    "30+": float((scored >= 30).mean()),
                    "50+": float((scored >= 50).mean()),
                    "Out": float(innings.bat_out[:, index].mean()),
                    "n": n,
                }
            )
        for index, player in enumerate(innings.pool):
            bowled = innings.bowl_balls[:, index]
            if not (bowled > 0).any():
                continue
            wkts = innings.bowl_wkts[:, index]
            rows.append(
                {
                    "Team": innings.opponent,
                    "Player": player,
                    "kind": "bowl",
                    "Overs": float(bowled.mean() / 6),
                    "Wickets": float(wkts.mean()),
                    "Econ": float(6 * innings.bowl_runs[:, index].sum() / max(1, bowled.sum())),
                    "2+": float((wkts >= 2).mean()),
                    "3+": float((wkts >= 3).mean()),
                    "n": n,
                }
            )
    return pd.DataFrame(rows)


def match_result(batch: MatchBatch, i: int, overs: int) -> dict:
    """Legacy match dict for simulation i (requires record=True)."""
    target = int(batch.targets[i])
    first = (
        innings_result(batch.first, i, None, overs)
        if batch.first.records is not None
        else None
    )
    second = innings_result(batch.second, i, target, overs)
    return {
        "first": first,
        "second": second,
        "winner": batch.winner[i],
        "margin": batch.margin[i],
        "super_over": bool(batch.super_over[i]),
    }


# ---------------------------------------------------------------------------
# optimisation
# ---------------------------------------------------------------------------

def win_probability(plans, models, meta, model_name, conditions, side: int, seeds) -> float:
    batch = simulate_match_batch(plans[0], plans[1], models, meta, model_name, conditions, seeds)
    winners = np.array(batch.winner)
    name = plans[side].name
    return float(np.mean(winners == name) + 0.5 * np.mean(winners == "Tie"))


def optimise_team(
    plans,
    models,
    meta,
    model_name,
    conditions,
    side: int,
    what: str = "order",
    sims: int = 100,
    rounds: int = 3,
    top: int = 8,
    seed: int = 4242,
    progress=None,
) -> dict:
    """Hill-climb one team's batting order ("order") or bowling options
    ("bowlers") to maximise its win probability.

    Every candidate is scored on the same random streams (common random
    numbers), so differences reflect the change, not luck. A change is kept
    only if it beats the incumbent by more than `margin`.
    """
    from dataclasses import replace

    seeds = list(range(seed, seed + sims))
    plans = list(plans)
    team = plans[side]
    minimum = int(np.ceil(conditions.overs / bowling_quota(conditions.overs)))

    def evaluate(candidate: TeamPlan) -> float:
        trial = list(plans)
        trial[side] = candidate
        return win_probability(trial, models, meta, model_name, conditions, side, seeds)

    start = evaluate(team)
    best, best_score = team, start
    margin = 0.5 / sims
    history = []
    evaluations = 1
    for _ in range(rounds):
        candidates = []
        if what == "order":
            order = list(best.xi)
            for i in range(min(top, len(order)) - 1):
                swapped = order[:]
                swapped[i], swapped[i + 1] = swapped[i + 1], swapped[i]
                candidates.append((f"{order[i]} and {order[i + 1]} swap", replace(best, xi=swapped)))
        else:
            pool = list(best.bowlers)
            for player in best.xi:
                if player in pool and len(pool) - 1 >= minimum:
                    candidates.append((f"drop {player}", replace(best, bowlers=[p for p in pool if p != player])))
                elif player not in pool:
                    candidates.append((f"add {player}", replace(best, bowlers=pool + [player])))
        improved = None
        for label, candidate in candidates:
            score = evaluate(candidate)
            evaluations += 1
            if progress:
                progress(evaluations)
            if score > best_score + margin and (improved is None or score > improved[2]):
                improved = (label, candidate, score)
        if improved is None:
            break
        history.append({"change": improved[0], "win": improved[2]})
        best, best_score = improved[1], improved[2]
    # Confirm on fresh random streams, three times larger: gains found on one
    # set of draws can be luck. Keep the change only if it holds up.
    confirm_seeds = list(range(seed + 100_000, seed + 100_000 + 3 * sims))
    confirmed_start, confirmed_final = start, best_score
    if history:
        def confirm(candidate: TeamPlan) -> float:
            trial = list(plans)
            trial[side] = candidate
            return win_probability(trial, models, meta, model_name, conditions, side, confirm_seeds)

        confirmed_start, confirmed_final = confirm(team), confirm(best)
        evaluations += 2
        if confirmed_final <= confirmed_start:
            best, history = team, []
            confirmed_final = confirmed_start
    return {
        "plan": best,
        "start": confirmed_start,
        "final": confirmed_final,
        "changes": history,
        "evaluations": evaluations,
        "sims": sims,
        "confirm_sims": 3 * sims,
    }
