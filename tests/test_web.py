"""The unified web site: pages, the Lab API, and parity with the Lab code
the Streamlit app runs (same request and seed give the same numbers)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from lab_core import build_match, cached_artifacts, era_settings, execute
from web.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def wait(client, job):
    for _ in range(600):
        state = client.get(f"/api/lab/jobs/{job}").json()
        if state["state"] in ("done", "error"):
            return state
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def request_for(meta: dict) -> dict:
    teams = [{"name": d["name"], "xi": d["xi"], "bowlers": d["bowlers"]} for d in meta["defaults"]]
    return {"profile": "modern", "model": "xgboost", "venue": meta["venue"], "teams": teams,
            "toss_winner": teams[0]["name"], "toss_decision": "bat", "simulations": 50, "era": "next",
            "overs": 20, "impact_rule": False, "super_over": True, "ground": 0.25, "situation": None, "seed": 3}


def test_pages_and_assets(client):
    for path in ["/", "/results", "/results/abc123", "/matchups", "/model", "/auction", "/auction/r/ABCDEF",
                 "/static/main.js", "/static/site.css", "/embed/metal.html", "/embed/particles.html",
                 "/auction/static/app.js", "/assets/flood_mast.webp", "/health", "/auction/health"]:
        assert client.get(path).status_code == 200, path
    assert 'data-base="/auction"' in client.get("/auction").text
    old = client.get("/r/ABCDEF", follow_redirects=False)
    assert old.status_code == 301 and old.headers["location"] == "/auction/r/ABCDEF"


def test_meta_and_derive(client):
    meta = client.get("/api/lab/meta?profile=modern").json()
    assert len(meta["defaults"]) == 2 and all(len(d["xi"]) == 11 for d in meta["defaults"])
    assert meta["venue"] in meta["venues"]
    req = request_for(meta)
    derived = client.post("/api/lab/derive", json={**req, "ground": 0.25}).json()
    assert derived["problems"] == []
    broken = {**req, "teams": [req["teams"][0], {**req["teams"][1], "xi": req["teams"][0]["xi"]}]}
    assert any("In both teams" in p for p in client.post("/api/lab/derive", json=broken).json()["problems"])
    assert client.get("/api/lab/meta?profile=nope").status_code == 404


def test_simulate_matches_lab_core(client):
    meta = client.get("/api/lab/meta?profile=modern").json()
    req = request_for(meta)
    started = client.post("/api/lab/simulate", json=req).json()
    if started["job"]:
        assert wait(client, started["job"])["state"] == "done"
    view = client.get(f"/api/lab/runs/{started['id']}").json()

    core_meta, _, models = cached_artifacts("modern")
    teams = [{**t, "captain": None} for t in req["teams"]]
    plans, conditions = build_match(teams, venue=req["venue"], toss_winner=req["toss_winner"], toss_decision="bat",
                                    overs=20, impact_rule=False, era=era_settings("next", core_meta), super_over=True,
                                    situation=None, ground=0.25)
    run = execute(plans, models, core_meta, "xgboost", conditions, 50, 3, "modern")
    distribution = run["distribution"]
    first = distribution["first_team"].iloc[0]
    rate = float((distribution["winner"] == first).mean())
    assert view["verdict"]["p_first"] == round(100 * rate, 1)
    assert view["metrics"]["items"][0]["value"] == f"{distribution['first_runs'].mean():.0f}"
    assert view["verdict"]["margin"] == run["result"]["margin"]

    again = client.get(f"/api/lab/runs/{started['id']}?sim=7").json()
    assert again["sim"] == 7
    assert client.get(again["replay"]).status_code == 200
    csv = client.get(f"/api/lab/runs/{started['id']}/simulations.csv")
    assert csv.status_code == 200 and csv.text.count("\n") == 51
    assert client.get("/api/lab/runs/unknown").status_code == 404


def test_bad_requests(client):
    meta = client.get("/api/lab/meta?profile=modern").json()
    req = request_for(meta)
    unknown = {**req, "teams": [{**req["teams"][0], "xi": ["Nobody"] + req["teams"][0]["xi"][1:]}, req["teams"][1]]}
    assert client.post("/api/lab/simulate", json=unknown).status_code == 400
    assert client.post("/api/lab/simulate", json={**req, "venue": "Mars"}).status_code == 400


def test_matchup_and_model(client):
    mu = client.get("/api/lab/matchup", params={"profile": "modern", "batter": "V Kohli", "bowler": "JJ Bumrah",
                                                "phase": "death", "innings": 2, "era": "next"}).json()
    assert mu["blocks"][0]["type"] == "metrics"
    model = client.get("/api/lab/model").json()
    assert any(b["type"] == "cards" for b in model["blocks"])


def test_auction_router_mounted(client):
    room = client.post("/auction/api/rooms", json={"name": "Test", "player": "A", "token": "t" * 20})
    assert room.status_code == 200, room.text
    code = room.json()["code"]
    assert client.get(f"/auction/api/rooms/{code}").status_code == 200
