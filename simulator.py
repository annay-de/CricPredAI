from __future__ import annotations
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Tuple, Optional
import numpy as np
import pandas as pd
import joblib

from data_pipeline import phase_from_over

DEFAULT_DISMISSAL_PROBABILITIES = {
    "caught": 0.6325,
    "caught_and_bowled": 0.0279,
    "bowled": 0.1681,
    "lbw": 0.0610,
    "stumped": 0.0267,
    "run_out": 0.0825,
    "hit_wicket": 0.0013,
}

ART = Path(__file__).resolve().parent / "artifacts"


def available_profiles(root: Optional[Path] = None) -> list[str]:
    profile_root = Path(root or ART) / "profiles"
    if profile_root.exists():
        profiles = sorted(
            (
                path.name
                for path in profile_root.iterdir()
                if path.is_dir() and (path / "metadata.json").exists()
            ),
            key=lambda name: (name != "modern", name),
        )
        if profiles:
            return profiles
    return ["modern"]


@lru_cache(maxsize=int(os.environ.get("ARTIFACT_CACHE", "2")))
def shared_artifacts(profile: str = "modern"):
    """One loaded copy of a profile per process, shared by the Lab and the
    auction. ARTIFACT_CACHE caps how many profiles stay loaded (each takes
    roughly 80 to 100 MB)."""
    return load_artifacts(profile)


def load_artifacts(profile: str = "modern", root: Optional[Path] = None):
    base = Path(root or ART)
    profile_dir = base / "profiles" / profile
    if profile_dir.exists():
        metadata_path = profile_dir / "metadata.json"
        report_path = profile_dir / "model_report.csv"
        models_dir = profile_dir / "models"
    elif profile == "modern":
        metadata_path = base / "metadata.json"
        report_path = base / "model_report.csv"
        models_dir = base / "models"
    else:
        raise ValueError(
            f"Unknown artifact profile {profile!r}. Available profiles: {available_profiles()}"
        )

    with open(metadata_path, encoding="utf-8") as f:
        meta = json.load(f)
    report = pd.read_csv(report_path) if report_path.exists() else pd.DataFrame()
    models = {}
    load_errors = {}
    for p in models_dir.glob("*.joblib"):
        try:
            models[p.stem] = joblib.load(p)
        except Exception as exc:
            load_errors[p.stem] = str(exc)
    warnings = []
    if int(meta.get("artifact_schema", 0)) < 4:
        warnings.append(
            "Legacy v3 artifacts detected. Retrain with train_models.py to use "
            "leakage-safe state, chase context, and learned calibration."
        )
    elif int(meta.get("artifact_schema", 0)) < 8:
        warnings.append(
            "These artifacts predate era, style-matchup and head-to-head "
            "features. Retrain with train_models.py."
        )
    if load_errors:
        warnings.append(f"Could not load model artifacts: {sorted(load_errors)}")
    meta.setdefault("profile", profile)
    meta["_available_profiles"] = available_profiles(root)
    meta["_artifact_warnings"] = warnings
    return meta, report, models


def bowling_quota(overs: int = 20) -> int:
    """Maximum overs per bowler: one fifth of the innings, rounded up."""
    return max(1, int(np.ceil(int(overs) / 5)))


def phase_for_over(over: int, overs: int = 20) -> str:
    """Phase boundaries scaled to the match length (6/16 in a 20-over game)."""
    overs = int(overs)
    if overs >= 20:
        return phase_from_over(over)
    if overs <= 2:
        return "death"
    powerplay_end = max(1, int(round(overs * 0.3)))
    death_start = overs - max(1, int(round(overs * 0.2)))
    if over < powerplay_end:
        return "powerplay"
    if over >= death_start:
        return "death"
    return "middle"


class BowlingAllocator:
    """Phase-aware over allocation from a user-approved bowling pool.

    Precomputes every bowler's phase score, reserve and workload target once,
    so batched simulations can allocate thousands of overs cheaply.
    """

    PHASES = ["powerplay", "middle", "death"]

    def __init__(self, bowlers: List[str], meta: dict, overs: int = 20):
        self.bowlers = list(bowlers)
        self.overs = int(overs)
        self.quota = bowling_quota(overs)
        roles = meta.get("roles", {})
        strength = max(0.0, float(meta.get("bowling_phase_selection_strength", 1.0)))
        total_usage = sum(
            np.sqrt(max(0.0, float(roles.get(b, {}).get("effective_bowl_balls", 0.0))) + 60.0)
            for b in self.bowlers
        )
        self.base = {}
        self.reserve = {}
        self.expected = {}
        for b in self.bowlers:
            record = roles.get(b, {})
            usage_weight = np.sqrt(
                max(0.0, float(record.get("effective_bowl_balls", record.get("bowl_balls", 0)))) + 60.0
            )
            self.expected[b] = min(
                float(self.quota),
                float(self.overs) * usage_weight / max(1.0, total_usage),
            )
            phases = record.get("bowling_phases", {})
            for index, phase in enumerate(self.PHASES):
                score = strength * float(phases.get(phase, {}).get("selection_score", 0.0))
                score += 0.10 * float(record.get("bowling_score", 0.0))
                if record.get("role") in ["bowler", "all-rounder"]:
                    score += 0.16
                self.base[(b, phase)] = score
                if phase == "death":
                    self.reserve[(b, phase)] = 0
                    continue
                future = self.PHASES[index + 1:]
                future_share = sum(
                    max(0.0, float(phases.get(f, {}).get("usage_share", 0.0))) for f in future
                )
                current = float(phases.get(phase, {}).get("selection_score", 0.0))
                best_future = max(
                    (float(phases.get(f, {}).get("selection_score", 0.0)) for f in future),
                    default=current,
                )
                raw = float(self.quota) * future_share
                reserve = int(np.ceil(raw)) if best_future > current + 0.08 else int(np.rint(raw))
                self.reserve[(b, phase)] = int(np.clip(reserve, 0, self.quota - 1))

    def choose(
        self,
        over: int,
        used: Dict[str, int],
        prev: Optional[str],
        planned: Optional[str] = None,
    ) -> str:
        phase = phase_for_over(over, self.overs)
        if (
            planned
            and planned in self.bowlers
            and planned != prev
            and used.get(planned, 0) < self.quota
        ):
            return planned
        candidates = [b for b in self.bowlers if used.get(b, 0) < self.quota and b != prev]
        if not candidates:
            candidates = [b for b in self.bowlers if used.get(b, 0) < self.quota] or self.bowlers
        safe = [b for b in candidates if used.get(b, 0) < self.quota - self.reserve[(b, phase)]]
        if safe:
            candidates = safe

        def score(b: str) -> float:
            return self.base[(b, phase)] - 0.18 * max(
                0.0, used.get(b, 0) + 1 - self.expected[b]
            )

        return max(candidates, key=score)


def choose_bowler(bowlers: List[str], meta: dict, over: int, bowler_overs: Dict[str,int], prev_bowler: Optional[str], overs: int = 20) -> Tuple[str,str]:
    allocator = BowlingAllocator(bowlers, meta, overs=overs)
    chosen = allocator.choose(over, bowler_overs, prev_bowler)
    phase = phase_for_over(over, overs)
    phase_record = meta.get("roles", {}).get(chosen, {}).get("bowling_phases", {}).get(phase, {})
    sample = int(phase_record.get("balls", 0))
    reason = (
        f"selected for {phase} from the user-approved bowling options using "
        f"Bayesian-smoothed phase record ({sample} historical balls), workload, "
        "and the over limit"
    )
    return chosen, reason


def resolve_bowling_options(
    bowling_xi: List[str],
    selected_bowlers: Optional[List[str]],
    meta: dict,
    overs: int = 20,
) -> List[str]:
    xi = list(dict.fromkeys(bowling_xi))
    minimum = int(np.ceil(int(overs) / bowling_quota(overs)))
    if selected_bowlers is not None:
        selected = [
            player
            for player in dict.fromkeys(selected_bowlers)
            if player in xi
        ]
        if len(selected) < minimum:
            raise ValueError(
                f"At least {'five' if minimum == 5 else minimum} selected bowlers must belong to the playing XI."
            )
        return selected

    roles = meta.get("roles", {})
    ranked = sorted(
        xi,
        key=lambda player: (
            roles.get(player, {}).get("role") in {"bowler", "all-rounder"},
            float(roles.get(player, {}).get("effective_bowl_balls", 0.0)),
            float(roles.get(player, {}).get("bowling_score", 0.0)),
        ),
        reverse=True,
    )
    primary = [
        player
        for player in ranked
        if roles.get(player, {}).get("role") in {"bowler", "all-rounder"}
        and float(roles.get(player, {}).get("bowl_balls", 0.0)) >= 30
    ]
    target_count = min(7, max(5, len(primary)))
    selected = primary[:target_count]
    for player in ranked:
        if player not in selected:
            selected.append(player)
        if len(selected) >= target_count:
            break
    return selected


def default_era(meta: dict, season: Optional[int] = None) -> dict:
    """Era settings for the model: the season's scoring environment.

    With no season, project the next season: env_rpo is the latest season's
    run rate, inside the Impact Player era if that season was.
    """
    environment = meta.get("season_environment", {})
    if not environment:
        return {"impact_era": 0, "env_rpo": 8.0}
    seasons = sorted(int(key) for key in environment)
    if season is not None and str(season) in environment:
        record = environment[str(season)]
        return {"impact_era": int(record["impact_era"]), "env_rpo": float(record["env_rpo"])}
    latest = environment[str(seasons[-1])]
    return {"impact_era": int(latest["impact_era"]), "env_rpo": float(latest["rpo"])}


def simulate_distribution(n, team1, team2, xi1, xi2, models, meta, model_name, venue, toss_winner, toss_decision,
                          seed=None, bowlers1=None, bowlers2=None):
    """n simulations of a match as a DataFrame (used by validate_simulator.py)."""
    from engine import Conditions, TeamPlan, distribution_frame, simulate_match_batch

    plan1 = TeamPlan(team1, list(xi1), resolve_bowling_options(xi1, bowlers1, meta))
    plan2 = TeamPlan(team2, list(xi2), resolve_bowling_options(xi2, bowlers2, meta))
    era = default_era(meta)
    conditions = Conditions(venue=venue, toss_winner=toss_winner, toss_decision=toss_decision,
                            impact_rule=False, impact_era=era["impact_era"], env_rpo=era["env_rpo"])
    if seed is None:
        seed = int(np.random.default_rng().integers(0, 2**31 - 1 - n))
    batch = simulate_match_batch(plan1, plan2, models, meta, model_name, conditions, range(int(seed), int(seed) + int(n)))
    return distribution_frame(batch)


def representative_seed(distribution: pd.DataFrame) -> Optional[int]:
    if distribution.empty or "seed" not in distribution or distribution["seed"].isna().all():
        return None
    winner_counts = distribution["winner"].value_counts()
    modal_winner = str(winner_counts.index[0])
    candidates = distribution[distribution["winner"].eq(modal_winner)].copy()
    centers = candidates[["first_runs", "second_runs"]].median()
    scales = candidates[["first_runs", "second_runs"]].std().replace(0, 1).fillna(1)
    candidates["_representative_distance"] = (
        ((candidates[["first_runs", "second_runs"]] - centers) / scales) ** 2
    ).sum(axis=1)
    return int(
        candidates.sort_values(
            ["_representative_distance", "sim"],
            kind="stable",
        ).iloc[0]["seed"]
    )
    
