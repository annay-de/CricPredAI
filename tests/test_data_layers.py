"""Tests for the data-fitted pieces around the outcome model."""
from __future__ import annotations

import numpy as np
import pytest

from bowling_model import LearnedAllocator
from data_pipeline import OUTCOMES
from elasticity import season_elasticity, shape_vector
from engine import Conditions, Context
from simulator import load_artifacts

IDX = {o: k for k, o in enumerate(OUTCOMES)}


@pytest.fixture(scope="module")
def artifacts():
    meta, _, models = load_artifacts("modern")
    return meta, models


def test_season_elasticity_recovers_a_known_relationship():
    # sixes' share doubles when the run rate rises by 26%: slope log2/log1.26 = 3
    seasons = {str(s): {"rpo": 8.0 * 1.26 ** k} for k, s in enumerate(range(2010, 2015))}
    freq = {}
    for k, s in enumerate(range(2010, 2015)):
        freq[str(s)] = {"0": 0.35, "1": 0.37, "2": 0.06, "3": 0.003, "4": 0.11, "6": 0.04 * 2 ** k}
    slopes = season_elasticity(freq, seasons)
    assert slopes["6"] == pytest.approx(3.0, abs=0.01)
    assert abs(slopes["1"]) < 1e-6


def test_shape_vector_moves_runs_but_not_wickets_or_extras():
    vector = shape_vector({"0": -0.8, "4": 0.8, "6": 3.0}, 1.1, 1.0)
    assert vector[IDX["6"]] > vector[IDX["4"]] > 0 > vector[IDX["0"]]
    assert vector[IDX["W"]] == 0 and vector[IDX["WD"]] == 0


def test_metadata_carries_fitted_pieces(artifacts):
    meta, _ = artifacts
    for key in ("outcome_elasticity", "bowling_choice", "legends", "venue_effects", "venue_effects_all"):
        assert meta.get(key), key
    assert 0 < float(meta.get("era_shift_scale", 1.0)) <= 1.0
    assert float(meta["layer_strengths"]["venue"]) <= 0.25


def test_tiny_samples_barely_move_in_legends(artifacts):
    meta, _ = artifacts
    peaks = meta["legends"]["batters"]
    small = [v for v in peaks.values() if v["balls"] < 20]
    assert small, "expected some players with tiny records"
    assert all(abs(v["run"] - 1) < 0.08 for v in small)
    # an established great keeps a real peak
    assert peaks["CH Gayle"]["run"] > 1.05


def test_legends_mode_changes_a_great_players_ball(artifacts):
    meta, models = artifacts
    base = Context(models, meta, "xgboost", Conditions(venue="Wankhede Stadium"))
    peak = Context(models, meta, "xgboost", Conditions(venue="Wankhede Stadium", legends=True))
    normal = base.layer_logs("CH Gayle", "JJ Bumrah", 1, 1)["legend"]
    legend = peak.layer_logs("CH Gayle", "JJ Bumrah", 1, 1)["legend"]
    assert np.allclose(normal, 0)
    assert not np.allclose(legend, 0)


def test_learned_allocator_obeys_the_rules(artifacts):
    meta, _ = artifacts
    pool = ["JJ Bumrah", "TA Boult", "DL Chahar", "KV Sharma", "HH Pandya", "Rashid Khan"]
    rng = np.random.default_rng(0)
    for _ in range(30):
        alloc = LearnedAllocator(pool, meta, overs=20, plan={19: "JJ Bumrah"})
        used, sequence = {}, []
        for over in range(20):
            choice = alloc.choose(over, used, sequence, planned=alloc.plan.get(over), u=float(rng.random()))
            assert not sequence or choice != sequence[-1]
            used[choice] = used.get(choice, 0) + 1
            assert used[choice] <= 4
            sequence.append(choice)
        assert sequence[19] == "JJ Bumrah"
        p = alloc.probabilities(5, {}, sequence[:5], {}, {}, set(), 0)
        assert p.sum() == pytest.approx(1.0)


def test_captain_habits_change_bowling_choices(artifacts):
    meta, _ = artifacts
    captains = meta["bowling_choice"]["captains"]
    assert "MS Dhoni" in captains
    pool = ["DL Chahar", "RA Jadeja", "Imran Tahir", "DJ Bravo", "SN Thakur"]
    league = LearnedAllocator(pool, meta).probabilities(17, {"DL Chahar": 2}, ["DL Chahar", "RA Jadeja"], {}, {}, set(), 0)
    dhoni = LearnedAllocator(pool, meta, captain="MS Dhoni").probabilities(17, {"DL Chahar": 2}, ["DL Chahar", "RA Jadeja"], {}, {}, set(), 0)
    assert not np.allclose(league, dhoni)
