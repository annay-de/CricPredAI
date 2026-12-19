from __future__ import annotations

import numpy as np
import pandas as pd

from simulator import (
    available_profiles,
    choose_bowler,
    load_artifacts,
    representative_seed,
    resolve_bowling_options,
)


def test_modern_and_lifetime_profiles_are_independent():
    assert set(available_profiles()) >= {"modern", "lifetime"}
    modern_meta, _, modern_models = load_artifacts("modern")
    lifetime_meta, _, lifetime_models = load_artifacts("lifetime")

    assert modern_meta["profile"] == "modern"
    assert modern_meta["recency_weight_half_life_years"] == 5.0
    assert lifetime_meta["profile"] == "lifetime"
    assert lifetime_meta["equal_weight_lifetime_data"] is True
    assert {"baseline_prior", "sgd_logistic", "xgboost"} <= set(modern_models)
    assert {"baseline_prior", "sgd_logistic", "xgboost"} <= set(lifetime_models)
    assert (
        modern_meta["roles"]["SR Tendulkar"]["effective_bat_balls"]
        < lifetime_meta["roles"]["SR Tendulkar"]["effective_bat_balls"]
    )


def test_representative_scorecard_seed_comes_from_modal_outcome():
    distribution = pd.DataFrame(
        [
            {"sim": 1, "seed": 1001, "winner": "Strong", "first_runs": 190, "second_runs": 150},
            {"sim": 2, "seed": 1002, "winner": "Strong", "first_runs": 180, "second_runs": 160},
            {"sim": 3, "seed": 1003, "winner": "Strong", "first_runs": 200, "second_runs": 140},
            {"sim": 4, "seed": 1004, "winner": "Weak", "first_runs": 150, "second_runs": 151},
        ]
    )

    assert representative_seed(distribution) == 1001


def test_bowling_selection_uses_learned_phase_role():
    meta = {
        "bowling_phase_selection_strength": 1.0,
        "roles": {
            "New-ball specialist": {
                "role": "bowler",
                "bowling_score": 0.0,
                "effective_bowl_balls": 600,
                "bowling_phases": {
                    "powerplay": {"selection_score": 1.2, "balls": 360},
                    "death": {"selection_score": -0.8, "balls": 30},
                },
            },
            "Death specialist": {
                "role": "bowler",
                "bowling_score": 0.0,
                "effective_bowl_balls": 600,
                "bowling_phases": {
                    "powerplay": {"selection_score": -0.8, "balls": 30},
                    "death": {"selection_score": 1.2, "balls": 360},
                },
            },
        },
    }
    bowlers = ["New-ball specialist", "Death specialist"]

    powerplay, _ = choose_bowler(bowlers, meta, 0, {}, None)
    death, _ = choose_bowler(bowlers, meta, 18, {}, None)

    assert powerplay == "New-ball specialist"
    assert death == "Death specialist"


def test_allocator_reserves_capacity_for_a_death_specialist():
    meta = {
        "bowling_phase_selection_strength": 1.0,
        "roles": {
            "Death specialist": {
                "role": "bowler",
                "effective_bowl_balls": 500,
                "bowling_phases": {
                    "middle": {
                        "selection_score": 0.9,
                        "usage_share": 0.30,
                    },
                    "death": {
                        "selection_score": 1.2,
                        "usage_share": 0.60,
                    },
                },
            },
            "Middle specialist": {
                "role": "bowler",
                "effective_bowl_balls": 500,
                "bowling_phases": {
                    "middle": {
                        "selection_score": 0.6,
                        "usage_share": 0.80,
                    },
                    "death": {
                        "selection_score": -0.5,
                        "usage_share": 0.05,
                    },
                },
            },
        },
    }

    chosen, _ = choose_bowler(
        ["Death specialist", "Middle specialist"],
        meta,
        over=12,
        bowler_overs={"Death specialist": 1, "Middle specialist": 0},
        prev_bowler=None,
    )

    assert chosen == "Middle specialist"


def test_explicit_bowling_options_are_honored_and_require_five():
    xi = [f"Player {index}" for index in range(1, 12)]
    selected = xi[3:8]

    assert resolve_bowling_options(xi, selected, {}) == selected

    try:
        resolve_bowling_options(xi, xi[:4], {})
    except ValueError as exc:
        assert "At least five" in str(exc)
    else:
        raise AssertionError("Four explicit bowling options should be rejected.")


