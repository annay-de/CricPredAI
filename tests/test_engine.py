from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from engine import (
    Conditions,
    TeamPlan,
    distribution_frame,
    lineups,
    match_result,
    player_projections,
    simulate_match_batch,
)
from data_pipeline import OUTCOMES
from simulator import load_artifacts

XI_A = [
    "RD Rickelton", "RG Sharma", "SA Yadav", "Tilak Varma", "Naman Dhir", "HH Pandya",
    "MJ Santner", "SN Thakur", "TA Boult", "JJ Bumrah", "AM Ghazanfar",
]
XI_B = [
    "Shubman Gill", "B Sai Sudharsan", "JC Buttler", "Washington Sundar", "M Shahrukh Khan",
    "R Tewatia", "Rashid Khan", "JO Holder", "K Rabada", "Mohammed Siraj", "M Prasidh Krishna",
]


@pytest.fixture(scope="module")
def artifacts():
    meta, _, models = load_artifacts("modern")
    return meta, models


def plans(**kwargs):
    a = TeamPlan("A", list(XI_A), XI_A[5:], **kwargs.get("a", {}))
    b = TeamPlan("B", list(XI_B), XI_B[3:], **kwargs.get("b", {}))
    return a, b


def test_any_simulation_replays_exactly(artifacts):
    meta, models = artifacts
    a, b = plans()
    conditions = Conditions(venue="Wankhede Stadium", toss_winner="A", toss_decision="bat")
    batch = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, range(500, 520))
    single = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, [507], record=True)
    assert batch.first.runs[7] == single.first.runs[0]
    assert batch.second.runs[7] == single.second.runs[0]
    assert batch.winner[7] == single.winner[0]
    result = match_result(single, 0, 20)
    assert result["first"]["batting_card"]["R"].sum() <= result["first"]["runs"]


def test_impact_substitute_bowls_when_batting_first_and_bats_when_chasing():
    team = TeamPlan("A", [f"P{i}" for i in range(1, 12)], ["P7", "P8", "P9", "P10", "P11"],
                    impact_in="Sub", impact_out="P11", impact_bat_at=6)
    batting, bowling = lineups(team, bats_first=True, impact_rule=True)
    assert batting.order == team.xi
    assert "Sub" in bowling.pool and "P11" not in bowling.pool
    batting, bowling = lineups(team, bats_first=False, impact_rule=True)
    assert batting.order[5] == "Sub" and "P11" not in batting.order
    assert len(batting.order) == 11
    assert bowling.pool == team.bowlers
    off_batting, off_bowling = lineups(team, bats_first=False, impact_rule=False)
    assert off_batting.order == team.xi


def test_shortened_match_respects_scaled_quota(artifacts):
    meta, models = artifacts
    a, b = plans()
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat", overs=10)
    batch = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, range(30))
    assert batch.first.balls.max() <= 60
    assert batch.first.bowl_balls.max() <= 12
    assert batch.second.bowl_balls.max() <= 12
    assert batch.first.progression.shape[1] == 10


def test_manual_bowling_plan_is_followed(artifacts):
    meta, models = artifacts
    a, b = plans(b={"bowling_plan": {0: "Rashid Khan", 19: "K Rabada"}})
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat")
    single = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, [11], record=True)
    overs = match_result(single, 0, 20)["first"]["over_summary"]
    assert overs.iloc[0]["bowler"] == "Rashid Khan"
    if len(overs) == 20:
        assert overs.iloc[19]["bowler"] == "K Rabada"


def test_chase_situation_starts_from_the_given_state(artifacts):
    meta, models = artifacts
    a, b = plans()
    situation = {"target": 200, "runs": 120, "wickets": 3, "balls": 84}
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat", situation=situation)
    batch = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, range(40))
    assert (batch.first.runs == 199).all()
    assert (batch.second.runs >= 120).all()
    assert (batch.second.wickets >= 3).all()
    assert (batch.second.balls >= 84).all()


def test_summaries_cover_every_simulation(artifacts):
    meta, models = artifacts
    a, b = plans()
    conditions = Conditions(venue="Eden Gardens", toss_winner="B", toss_decision="field")
    batch = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, range(25))
    frame = distribution_frame(batch)
    assert len(frame) == 25
    assert set(frame["winner"]) <= {"A", "B", "Tie"}
    projections = player_projections(batch)
    assert {"bat", "bowl"} <= set(projections["kind"])
    assert projections.loc[projections["kind"] == "bowl", "Overs"].max() <= 4.0


def test_vectorised_transform_matches_sklearn_pipeline():
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    from model_wrappers import FastPipelineOutcomeModel

    rng = np.random.default_rng(0)
    frame = pd.DataFrame({
        "x1": rng.normal(size=200),
        "x2": rng.normal(size=200),
        "c1": rng.choice(["a", "b", "c", "rare"], size=200, p=[0.4, 0.3, 0.27, 0.03]),
    })
    y = rng.choice(["0", "1", "W"], size=200)
    pipeline = Pipeline([
        ("pre", ColumnTransformer([
            ("num", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), ["x1", "x2"]),
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=8), ["c1"]),
        ], sparse_threshold=0.2)),
        ("classifier", LogisticRegression(max_iter=200)),
    ]).fit(frame, y)
    fast = FastPipelineOutcomeModel(pipeline, ["x1", "x2"], ["c1"])
    probe = frame.head(20).copy()
    probe.loc[0, "c1"] = "unseen"
    expected = pipeline.named_steps["pre"].transform(probe)
    expected = expected.toarray() if hasattr(expected, "toarray") else expected
    np.testing.assert_allclose(fast._transform(probe).toarray(), expected, atol=1e-9)


def test_outcome_log_loss_uses_outcome_column_order():
    from data_pipeline import OUTCOMES
    from probability import outcome_log_loss

    probabilities = np.full((2, len(OUTCOMES)), 0.01)
    probabilities[0, OUTCOMES.index("W")] = 0.9
    probabilities[1, OUTCOMES.index("B")] = 0.9
    probabilities /= probabilities.sum(axis=1, keepdims=True)
    expected = -np.mean(np.log([probabilities[0, OUTCOMES.index("W")], probabilities[1, OUTCOMES.index("B")]]))
    assert abs(outcome_log_loss(["W", "B"], probabilities) - expected) < 1e-12


def test_whole_match_impact_swap_bats_and_bowls():
    team = TeamPlan("A", [f"P{i}" for i in range(1, 12)], ["P7", "P8", "P9", "P10", "P11"],
                    impact_in="Sub", impact_out="P3", impact_bat_at=3, impact_when="start", impact_bowls=True)
    for bats_first in (True, False):
        batting, bowling = lineups(team, bats_first=bats_first, impact_rule=True)
        assert batting.order[2] == "Sub" and "P3" not in batting.order
        assert "Sub" in bowling.pool


def test_run_outs_can_dismiss_the_non_striker(artifacts):
    meta, models = artifacts
    meta = dict(meta, dismissal_probabilities={"run_out": 1.0}, run_out_non_striker_share=1.0)
    a, b = plans()
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat")
    single = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, [3], record=True)
    balls = match_result(single, 0, 20)["first"]["ball_by_ball"]
    first_wicket = balls[balls["wicket"]].iloc[0]
    fow = match_result(single, 0, 20)["first"]["fall_of_wickets"].iloc[0]
    # The dismissed player is the non-striker, not the batter who faced.
    assert fow["player"] != first_wicket["batter"]


def test_optimiser_never_ends_worse_than_it_started(artifacts):
    from engine import optimise_team

    meta, models = artifacts
    a, b = plans()
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat")
    result = optimise_team([a, b], models, meta, "baseline_prior", conditions, 0, "order", sims=20, rounds=1)
    assert result["final"] >= result["start"]
    assert sorted(result["plan"].xi) == sorted(a.xi)


def test_batting_order_is_followed_exactly(artifacts):
    meta, models = artifacts
    a, b = plans()
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat")
    batch = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, range(30))
    for i in range(30):
        batted = [p for k, p in enumerate(batch.first.order) if batch.first.bat_balls[i, k] > 0 or batch.first.bat_out[i, k]]
        assert batted == list(a.xi[: len(batted)])


def test_layers_use_fitted_elasticities(artifacts):
    meta, models = artifacts
    from elasticity import shape_vector
    from engine import elasticity

    season = elasticity(meta, "season")
    up = shape_vector(season, 1.1, 1.0)
    index = {o: k for k, o in enumerate(OUTCOMES)}
    # Higher scoring eras came with more sixes and fewer dots in real seasons.
    assert up[index["6"]] > 0 > up[index["0"]]
    assert up[index["W"]] == 0.0


def test_bowling_plan_holds_across_random_simulations(artifacts):
    meta, models = artifacts
    a, b = plans(b={"bowling_plan": {0: "Rashid Khan", 18: "K Rabada", 19: "Rashid Khan"}})
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat")
    batch = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, range(60), record=True)
    for i in range(60):
        overs = match_result(batch, i, 20)["first"]["over_summary"]
        assert overs.iloc[0]["bowler"] == "Rashid Khan"
        if len(overs) == 20:
            assert overs.iloc[18]["bowler"] == "K Rabada"
            assert overs.iloc[19]["bowler"] == "Rashid Khan"
        counts = overs["bowler"].value_counts()
        assert counts.max() <= 4


def test_bowler_choice_varies_between_simulations(artifacts):
    meta, models = artifacts
    a, b = plans()
    conditions = Conditions(venue="Eden Gardens", toss_winner="A", toss_decision="bat")
    batch = simulate_match_batch(a, b, models, meta, "baseline_prior", conditions, range(40), record=True)
    sequences = {tuple(match_result(batch, i, 20)["first"]["over_summary"]["bowler"]) for i in range(40)}
    assert len(sequences) > 5
