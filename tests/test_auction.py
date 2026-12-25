"""Auction: rules, fixtures, standings, lineups, concurrency and replay."""
from __future__ import annotations

import asyncio
import itertools
import json
import random
import time

import numpy as np
import pytest

from auction import ai as ai_mod
from auction import season as season_mod
from auction.lineup import auto_lineup, lineup_problem
from auction.room import Room, RoomError, home_grounds, load_pool
from auction.rules import Settings, SquadState, apply_settings, bid_problem, increment, max_bid, next_bid, pool_can_fill


# ----------------------------------------------------------------- rules

def test_increments_follow_ipl_steps():
    assert next_bid(None, 75) == 75
    assert next_bid(75, 75) == 80
    assert next_bid(95, 30) == 100
    assert next_bid(100, 30) == 110
    assert next_bid(190, 30) == 200
    assert next_bid(200, 30) == 220
    assert next_bid(480, 30) == 500
    assert next_bid(500, 30) == 525
    assert increment(99) == 5 and increment(1999) == 25


def test_bid_checks_purse_reserve_squad_and_overseas():
    s = Settings(purse=1000, squad_min=12, squad_max=14, overseas_max=2)
    squad = SquadState(purse=1000, players=[])
    # 11 more players at 30 lakh must stay affordable after this one.
    assert max_bid(s, squad, 30) == 1000 - 11 * 30
    assert bid_problem(s, squad, 670, 670, False, 30) is None
    assert bid_problem(s, squad, 670, 675, False, 30) == "the bid has moved on"
    assert "purse" in bid_problem(s, squad, 675, 675, False, 30)
    full_os = SquadState(purse=1000, players=[("a", 30, True), ("b", 30, True)])
    assert bid_problem(s, full_os, 50, 50, True, 30) == "no overseas places left"
    full = SquadState(purse=1000, players=[(str(i), 1, False) for i in range(14)])
    assert bid_problem(s, full, 50, 50, False, 30) == "your squad is full"


def test_settings_are_validated():
    s = Settings()
    problems = apply_settings(s, {"purse": 10, "pool": "nope", "squad_min": 20, "timer": 10})
    assert len(problems) == 2 and s.timer == 10 and s.purse == 12000 and s.pool == "next"


def test_pool_can_fill_checks_the_room():
    players = [{"name": str(i), "base": 30, "overseas": i % 3 == 0} for i in range(100)]
    assert pool_can_fill(Settings(squad_min=18), players, 5) is None
    assert "need" in pool_can_fill(Settings(squad_min=18), players, 6)


# ----------------------------------------------------------------- pools

@pytest.mark.parametrize("pool", ["next"])
def test_pool_is_complete_and_priced(pool):
    data = load_pool(pool)
    players = data["players"]
    assert len(players) > 250
    names = [p["name"] for p in players]
    assert len(names) == len(set(names))
    assert {p["role"] for p in players} == {"batter", "wicketkeeper", "all-rounder", "pace", "spin"}
    assert {p["base"] for p in players} <= {30, 40, 50, 75, 100, 125, 150, 200}
    values = [p["value"] for p in players]
    assert values == sorted(values, reverse=True)
    # base price never falls as value rises
    bases = [p["base"] for p in players]
    assert all(a >= b for a, b in zip(bases, bases[1:]))
    assert sum(1 for p in players if p["overseas"] is None) <= 10


def test_fair_prices_spend_the_room():
    players = load_pool("next")["players"]
    fair = ai_mod.fair_prices(players, 8, 12000, 22)
    top = sorted(players, key=lambda p: p["value"], reverse=True)[: 8 * 22]
    assert abs(sum(fair[p["name"]] for p in top) - 8 * 12000) < 8 * 12000 * 0.02
    assert all(fair[p["name"]] >= p["base"] for p in players)


# ----------------------------------------------------------------- fixtures

@pytest.mark.parametrize("n", range(2, 11))
@pytest.mark.parametrize("fmt", ["single", "double"])
def test_fixtures_cover_every_pair_and_balance_home(n, fmt):
    teams = [f"f{i}" for i in range(n)]
    homes = {t: f"ground {t}" for t in teams}
    fx = season_mod.fixtures(teams, fmt, homes)
    pairs = [frozenset((m["home"], m["away"])) for m in fx]
    assert all(m["home"] != m["away"] for m in fx)
    want = 1 if fmt == "single" else 2
    for a, b in itertools.combinations(teams, 2):
        assert pairs.count(frozenset((a, b))) == want
    home_counts = [sum(1 for m in fx if m["home"] == t) for t in teams]
    assert max(home_counts) - min(home_counts) <= (1 if fmt == "single" else 0)
    if fmt == "double":
        for a, b in itertools.permutations(teams, 2):
            assert sum(1 for m in fx if m["home"] == a and m["away"] == b) == 1
    for m in fx:
        assert m["venue"] == homes[m["home"]]
    # nobody plays twice in a round
    for r in {m["round"] for m in fx}:
        playing = [t for m in fx if m["round"] == r for t in (m["home"], m["away"])]
        assert len(playing) == len(set(playing))


def _done(mid, home, away, winner, r1, r2, w1=5, w2=5, o1="20.0", o2="20.0"):
    return {"id": mid, "stage": "league", "home": home, "away": away, "status": "done",
            "result": {"winner": winner, "innings": [
                {"team": home, "opponent": away, "runs": r1, "wickets": w1, "overs": o1, "batting": [], "bowling": []},
                {"team": away, "opponent": home, "runs": r2, "wickets": w2, "overs": o2, "batting": [], "bowling": []}]}}


def test_standings_points_and_net_run_rate():
    matches = [_done("1", "a", "b", "a", 200, 150), _done("2", "b", "c", "c", 160, 161, o2="18.0"),
               _done("3", "c", "a", "Tie", 170, 170), _done("4", "a", "c", "c", 120, 121, w1=10, o1="15.0", o2="10.0")]
    table = season_mod.standings(["a", "b", "c"], matches)
    rows = {r["team"]: r for r in table}
    assert rows["a"]["points"] == 3 and rows["c"]["points"] == 5 and rows["b"]["points"] == 0
    # bowled out in 15 overs counts as 20 for the net run rate
    a = rows["a"]
    assert a["balls_for"] == 120 + 120 + 120
    assert table[0]["team"] == "c"


def test_playoffs_follow_the_ipl_bracket():
    table = [{"team": t} for t in ["a", "b", "c", "d", "e"]]
    league = [{"id": "L1", "stage": "league", "status": "done", "home": "a", "away": "b"}]
    homes = {t: t for t in "abcde"}
    first = season_mod.next_playoffs("four", table, league, homes)
    assert {m["stage"] for m in first} == {"qualifier1", "eliminator"}
    q1 = dict(first[0], status="done", result={"winner": "b"})
    el = dict(first[1], status="done", result={"winner": "d"})
    second = season_mod.next_playoffs("four", table, league + [q1, el], homes)
    assert second[0]["stage"] == "qualifier2" and {second[0]["home"], second[0]["away"]} == {"a", "d"}
    q2 = dict(second[0], status="done", result={"winner": "a"})
    final = season_mod.next_playoffs("four", table, league + [q1, el, q2], homes)
    assert final[0]["stage"] == "final" and {final[0]["home"], final[0]["away"]} == {"a", "b"}


# ----------------------------------------------------------------- rooms

def _room(n_ai=3, **settings) -> Room:
    room = Room("TESTAA", "test")
    room.join("t" * 16, "Host")
    for k, v in settings.items():
        setattr(room.settings, k, v)
    for _ in range(n_ai):
        room.add_ai("m1")
    return room


def test_lineups_hidden_from_other_people():
    room = _room(1)
    room.join("u" * 16, "Guest")
    grounds = home_grounds("next")
    room.set_franchise("m2", {"name": "Guest XI", "home": grounds[-1]})
    v1, v2 = room.view("m1"), room.view("m2")
    assert v1["lineup"] is None
    assert v2["you"]["franchise"] and "lineups" not in json.dumps(v1["franchises"])


async def _auction_until_done(room: Room, seconds: float = 120):
    start = time.time()
    while room.auction["status"] not in {"main_done", "done"} and time.time() - start < seconds:
        room.tick()
        for f in room.ai_bidders():
            want = room.ai_wants(f)
            if want:
                try:
                    room.bid(None, f["id"], want[1], want[0], f"{f['id']}-{want}")
                except RoomError:
                    pass
        rtm = room.auction.get("rtm")
        if rtm:
            for f in room.ai_bidders():
                decision = room.ai_rtm(f)
                if decision:
                    room.rtm_action(None, f["id"], *decision)
                    break
            continue
        lot = room.auction["lot"]
        if lot and lot["ends_at"]:
            lot["ends_at"] = min(lot["ends_at"], time.time() + 0.01)
        if room.auction["between_until"]:
            room.auction["between_until"] = time.time()
        await asyncio.sleep(0)


def test_ai_auction_keeps_every_invariant():
    room = _room(4, squad_min=12, squad_max=15, main_list=90)
    room.start_auction("m1")
    asyncio.run(_auction_until_done(room))
    sold = room.auction["sold"]
    seen = set()
    for f in room.franchises.values():
        assert f["purse"] == room.settings.purse - sum(f["prices"].values()) >= 0
        assert len(f["players"]) <= room.settings.squad_max
        assert sum(1 for n in f["players"] if room.pool["by_name"][n]["overseas"]) <= room.settings.overseas_max
        assert not seen & set(f["players"])
        seen |= set(f["players"])
    assert seen == set(sold)
    assert any(e["kind"] == "rtm_offer" for e in room.events), "right-to-match should be offered to former teams"
    room.fill_squads("m1")
    room.end_auction("m1")
    for f in room.franchises.values():
        assert lineup_problem(f["lineup"], f["players"], room.pool["by_name"], room.settings) is None


def test_simultaneous_bids_are_serialised_and_retries_count_once():
    room = _room(0)
    grounds = home_grounds("next")
    room.set_franchise("m1", {"name": "Host XI", "home": grounds[0]})
    for i in range(2, 6):
        room.join(f"{i}" * 16, f"P{i}")
        room.set_franchise(f"m{i}", {"name": f"P{i} XI", "home": grounds[i]})
    room.start_auction("m1")
    room.auction["between_until"] = time.time() - 1
    room.tick()
    lot = room.auction["lot"]

    async def everyone_bids():
        async def one(mid, fid):
            async with room.lock:
                try:
                    room.bid(mid, fid, next_bid(lot["bid"], lot["base"]), lot["number"], f"{mid}-x")
                except RoomError:
                    pass
        tasks = [one(f"m{i}", f"f{i}") for i in range(1, 6)] * 3
        await asyncio.gather(*tasks)

    asyncio.run(everyone_bids())
    history = [h for h in room.auction["history"] if h["number"] == lot["number"]]
    # every franchise used one client id, so at most one bid each, and each
    # accepted bid is exactly one increment above the last
    assert len(history) == len({h["franchise"] for h in history})
    amounts = [h["amount"] for h in history]
    assert amounts[0] == lot["base"]
    assert all(b == next_bid(a, lot["base"]) for a, b in zip(amounts, amounts[1:]))
    seqs = [e["seq"] for e in room.events]
    assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))


def test_paused_auction_rejects_bids_and_keeps_the_clock():
    room = _room(2)
    room.start_auction("m1")
    room.auction["between_until"] = time.time() - 1
    room.tick()
    room.pause("m1")
    lot = room.auction["lot"]
    with pytest.raises(RoomError):
        room.bid(None, "f1", lot["base"], lot["number"], "a")
    remaining = lot["remaining"]
    assert remaining > 0
    room.resume("m1")
    assert room.auction["lot"]["ends_at"] - time.time() == pytest.approx(max(3.0, remaining), abs=0.5)


def test_restore_round_trip():
    room = _room(2)
    room.start_auction("m1")
    restored = Room.restore(json.loads(json.dumps(room.snapshot())))
    assert restored.franchises == room.franchises
    assert restored.auction["queue"] == room.auction["queue"]


# ----------------------------------------------------------------- matches

def test_play_matches_the_engine_and_replays_exactly():
    from auction.match import play, team_plan
    from auction.models import MODEL_NAME, artifacts, conditions
    from engine import simulate_match_batch

    pool = load_pool("next")["by_name"]
    names = list(pool)[:40]
    settings = Settings()
    a = auto_lineup(names[:20], pool, "next", settings)
    b = auto_lineup(names[20:40], pool, "next", settings)
    A, B = team_plan("f1", a), team_plan("f2", b)
    meta, models = artifacts("next")
    venue = home_grounds("next")[0]
    r = play(A, B, pool="next", venue=venue, seed=7, toss_winner="f1", decision="field")
    batch = simulate_match_batch(A, B, models, meta, MODEL_NAME, conditions("next", venue, "f1", "field"), [7], record=True)
    assert [x["outcome"] for x in batch.first.records[0]["rows"]] == [x["outcome"] for x in r["innings"][0]["balls"]]
    assert [x["outcome"] for x in batch.second.records[0]["rows"]] == [x["outcome"] for x in r["innings"][1]["balls"]]
    assert r["winner"] == batch.winner[0] or (r["winner"] == "Tie" and batch.winner[0] == "Tie")
    again = play(A, B, pool="next", venue=venue, seed=7, toss_winner="f1", decision="field")
    assert again == r
    # managed: pin the first eight overs and change the ninth; the start is unchanged
    overs = r["innings"][0]["over_summary"]
    plan = {o["over"] - 1: o["bowler"] for o in overs[:8]}
    plan[8] = next(p for p in r["innings"][0]["pool"] if p != overs[7]["bowler"] and p != overs[8]["bowler"])
    changed = play(A, B, pool="next", venue=venue, seed=7, toss_winner="f1", decision="field", overrides={1: {"bowl": {"plan": plan}}})
    before = [x for x in r["innings"][0]["balls"] if x["over"] < 8]
    after = [x for x in changed["innings"][0]["balls"] if x["over"] < 8]
    assert before == after
    assert changed["innings"][0]["over_summary"][8]["bowler"] == plan[8]


def test_right_to_match_follows_the_ipl_steps():
    room = _room(0)
    grounds = home_grounds("next")
    pool = load_pool("next")
    player = next(p for p in pool["players"] if p.get("last_team") == "Mumbai Indians")
    room.set_franchise("m1", {"name": "Mumbai Indians", "ipl": "Mumbai Indians", "home": grounds[0]})
    room.join("v" * 16, "Buyer")
    room.set_franchise("m2", {"name": "Buyers", "home": grounds[1]})
    room.start_auction("m1")
    assert room.franchises["f1"]["rtm_left"] == 6 and room.franchises["f2"]["rtm_left"] == 0
    room.auction["queue"].insert(0, {"name": player["name"], "set": "test"})
    room.auction["between_until"] = time.time() - 1
    room.tick()
    lot = room.auction["lot"]
    room.bid("m2", "f2", lot["base"], lot["number"], "b1")
    lot["ends_at"] = time.time() - 0.01
    room.tick()
    rtm = room.auction["rtm"]
    assert rtm and rtm["holder"] == "f1" and rtm["stage"] == "offer"
    with pytest.raises(RoomError):
        room.bid("m2", "f2", next_bid(lot["bid"], lot["base"]), lot["number"], "b2")
    room.rtm_action("m1", "f1", "use")
    raise_to = next_bid(next_bid(lot["base"], lot["base"]), lot["base"])
    with pytest.raises(RoomError):
        room.rtm_action("m2", "f2", "raise", lot["base"] + 1)
    room.rtm_action("m2", "f2", "raise", raise_to)
    room.rtm_action("m1", "f1", "match")
    sale = room.auction["sold"][player["name"]]
    assert sale == {"franchise": "f1", "price": raise_to, "fee": raise_to, "rtm": True}
    assert room.franchises["f1"]["rtm_left"] == 5
    assert room.franchises["f1"]["purse"] == room.settings.purse - raise_to


def test_mini_auction_caps_overseas_pay_not_the_purse():
    from auction.rules import player_fee
    s = Settings(auction_type="mini")
    assert player_fee(s, 2500, True) == 1800 and player_fee(s, 2500, False) == 2500
    assert player_fee(Settings(auction_type="mega"), 2500, True) == 2500


def test_crest_specs_are_cleaned():
    from auction.room import clean_crest
    good = {"s": "heater", "p": "split", "c": ["#0b1a3c", "#1f4fd1", "#f2b705"], "e": "lion", "ec": "#f2b705",
            "o": "crown", "oc": "#f2b705", "b": "gold", "extra": "dropped"}
    assert clean_crest(good) == {k: v for k, v in good.items() if k != "extra"}
    assert clean_crest({**good, "c": ["red", "#000000", "#ffffff"]}) is None
    assert clean_crest({**good, "e": "<script>"}) is None
    assert clean_crest("lion") is None
    room = _room(0)
    room.set_franchise("m1", {"name": "Crest XI", "home": home_grounds("next")[0], "crest": good, "colours": ["#0b1a3c", "#1f4fd1"]})
    f = room.franchises["f1"]
    assert f["crest"]["e"] == "lion" and f["colours"] == ["#0b1a3c", "#1f4fd1"]
    assert room.view("m1")["franchises"][0]["crest"]["s"] == "heater"


def test_fill_ai_takeover_and_open_rooms():
    """Empty places can go to AI managers; a latecomer can run an AI side,
    even during the auction; listed rooms appear for anyone to join."""
    from fastapi.testclient import TestClient
    from auction import server

    room = Room("FILLAI", "Fill")
    host = room.join("h" * 20, "Host")["id"]
    room.fill_ai(host)
    assert len(room.franchises) == room.settings.max_franchises
    assert all(f["ai"] for f in room.franchises.values())
    with pytest.raises(RoomError):
        room.fill_ai("nobody")

    late = room.join("l" * 20, "Late")["id"]
    fid = next(iter(room.franchises))
    room.take_over(late, fid)
    f = room.franchises[fid]
    assert f["owner"] == late and not f["ai"] and room.members[late]["franchise"] == fid
    with pytest.raises(RoomError):
        room.take_over(late, list(room.franchises)[1])  # already runs one
    other = room.join("o" * 20, "Other")["id"]
    with pytest.raises(RoomError):
        room.take_over(other, fid)  # not an AI side any more

    with TestClient(server.app) as client:
        made = client.post("/api/rooms", json={"name": "Listed", "player": "A", "token": "a" * 20,
                                               "pool": "legends", "auction_type": "mini", "public": True}).json()
        hidden = client.post("/api/rooms", json={"name": "Hidden", "player": "B", "token": "b" * 20}).json()
        for code in (made["code"], hidden["code"]):  # someone is connected to each
            listed = server.hub.rooms[code]
            listed.sockets[listed.host] = {object()}
        rooms = client.get("/api/open-rooms").json()["rooms"]
        codes = {r["code"]: r for r in rooms}
        assert made["code"] in codes and hidden["code"] not in codes
        assert codes[made["code"]]["pool"] == "legends" and codes[made["code"]]["auction_type"] == "mini"
        assert len(client.get("/api/identities").json()) == 10


def test_close_room_and_admin_delete(monkeypatch):
    """The host can close a room: it stops, leaves the public list and takes
    no one new. With ADMIN_TOKEN set, a room can be removed for good."""
    from fastapi.testclient import TestClient
    from auction import server

    room = Room("CLOSE1", "Close")
    host = room.join("h" * 20, "Host")["id"]
    other = room.join("o" * 20, "Other")["id"]
    with pytest.raises(RoomError):
        room.close(other)
    room.settings.listed = True
    room.close(host)
    assert room.closed and room.locked and not room.settings.listed
    with pytest.raises(RoomError):
        room.join("n" * 20, "New")
    assert room.join("o" * 20, "Other")["id"] == other  # members can still look
    again = Room.restore(room.snapshot())
    assert again.closed

    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token-for-tests")
    with TestClient(server.app) as client:
        made = client.post("/api/rooms", json={"name": "Gone", "player": "A", "token": "a" * 20, "public": True}).json()
        code = made["code"]
        # listed, but nobody is connected: an abandoned room is not shown
        assert code not in {r["code"] for r in client.get("/api/open-rooms").json()["rooms"]}
        assert client.delete(f"/api/admin/rooms/{code}").status_code == 403
        assert client.delete(f"/api/admin/rooms/{code}", headers={"x-admin-token": "wrong"}).status_code == 403
        assert client.delete(f"/api/admin/rooms/{code}", headers={"x-admin-token": "s3cret-token-for-tests"}).json() == {"removed": code}
        assert client.get(f"/api/rooms/{code}").status_code == 404


def test_official_2027_mini_auction():
    """The 2027 mode: real retained squads and purses, the official list in
    the IPL's set order, mini-auction rules, IPL sides only, and matches that
    include players with no record in the data."""
    from auction.match import play, team_plan

    pool = load_pool("mini2027")
    room = Room("MINI27", "2027")
    host = room.join("h" * 20, "Host")["id"]
    room.change_settings(host, {"pool": "mini2027"})
    assert room.settings.auction_type == "mini"
    with pytest.raises(RoomError):
        room.set_franchise(host, {"name": "My XI", "home": home_grounds("mini2027")[0]})
    for _ in range(3):
        room.add_ai(host)
    room.start_auction(host)
    for f in room.franchises.values():
        kept = pool["retained"][f["ipl"]]
        assert f["players"] == [k["name"] for k in kept]
        assert f["purse"] == pool["purses"][f["ipl"]]
        assert f["rtm_left"] == 0
    queue = [q["name"] for q in room.auction["queue"]]
    retained = {k["name"] for v in pool["retained"].values() for k in v}
    assert not retained & set(queue)
    assert len(queue) == sum(1 for p in pool["players"] if "list_no" in p)
    assert room.auction["sets"][0]["name"] == "Capped batters 1"
    asyncio.run(_auction_until_done(room, 60))
    for f in room.franchises.values():
        bought = [n for n in f["players"] if n not in f["retained"]]
        assert f["purse"] == pool["purses"][f["ipl"]] - sum(f["prices"][n] for n in bought) >= 0
        assert not set(bought) & retained

    by_name = pool["by_name"]
    new = [p["name"] for p in pool["players"] if p.get("new")][:6]
    sides = list(room.franchises.values())[:2]
    a = auto_lineup(sides[0]["players"][:14] + new[:3], by_name, "mini2027", room.settings)
    b = auto_lineup(sides[1]["players"][:14] + new[3:6], by_name, "mini2027", room.settings)
    r = play(team_plan("f1", a), team_plan("f2", b), pool="mini2027", venue=home_grounds("mini2027")[0], seed=3,
             toss_winner="f1", decision="bat")
    assert r["winner"] in {"f1", "f2", "Tie"} and r["innings"][0]["balls"]


def test_solo_start_late_join_and_no_value_in_pool():
    """A host can start alone with no AI; a newcomer can bring a new side into
    the running auction; the season needs two sides; the pool never carries
    the model's player value."""
    from fastapi.testclient import TestClient
    from auction import server

    room = Room("SOLOAA", "Solo")
    grounds = home_grounds(room.settings.pool)
    host = room.join("h" * 20, "Host")["id"]
    with pytest.raises(RoomError):
        room.start_auction(host)  # no side yet
    room.set_franchise(host, {"name": "Solo Strikers", "short": "SOL", "home": grounds[0]})
    room.start_auction(host)
    assert room.phase == "auction" and len(room.franchises) == 1 and not room.locked
    with pytest.raises(RoomError):
        room.end_auction(host)  # a season needs two sides

    late = room.join("l" * 20, "Late")["id"]
    assert room.open_places() == room.settings.max_franchises - 1
    room.set_franchise(late, {"name": "Late Lions", "short": "LAT", "home": grounds[1]})
    f = room.franchise_of(late)
    assert f and f["purse"] == room.settings.purse and not room.members[late]["spectator"]
    assert len(room.franchises) == 2
    room.add_ai(host)  # AI sides can still be added while bidding is on
    assert len(room.franchises) == 3

    room.locked = True
    third = room.join("t" * 20, "Third")["id"]
    with pytest.raises(RoomError):
        room.set_franchise(third, {"name": "Locked Out", "short": "LCK", "home": grounds[2]})

    with TestClient(server.app) as client:
        made = client.post("/api/rooms", json={"name": "Pool", "player": "A", "token": "a" * 20}).json()
        players = client.get(f"/api/rooms/{made['code']}/pool").json()["players"]
        assert players and not any("value" in p for p in players)


def test_skip_set_vote_and_live_settings():
    """The host can skip the rest of a set only if everyone running a side
    agrees; timers can change during the auction, the purse cannot."""
    room = Room("SKIPST", "Skip")
    grounds = home_grounds(room.settings.pool)
    host = room.join("h" * 20, "Host")["id"]
    other = room.join("o" * 20, "Other")["id"]
    room.set_franchise(host, {"name": "Host XI", "short": "HST", "home": grounds[0]})
    room.set_franchise(other, {"name": "Other XI", "short": "OTH", "home": grounds[1]})
    room.add_ai(host)
    room.start_auction(host)
    room.auction["between_until"] = time.time() - 1
    room.tick()
    first_set = room.current_set()
    assert first_set and room.auction["lot"]

    room.change_settings(host, {"timer": 15, "timer_bid": 6})
    assert room.settings.timer == 15 and room.settings.timer_bid == 6
    with pytest.raises(RoomError):
        room.change_settings(host, {"purse": 5000})

    with pytest.raises(RoomError):
        room.propose_skip_set(other)  # host only
    room.propose_skip_set(host)
    assert room.auction["skip_vote"]["set"] == first_set
    room.vote_skip_set(other, False)  # one no ends it
    assert room.auction["skip_vote"] is None and room.current_set() == first_set

    room.propose_skip_set(host)
    room.vote_skip_set(other, True)  # everyone agrees: the set is skipped
    assert room.auction["skip_vote"] is None
    assert all(item["set"] != first_set for item in room.auction["queue"])
    assert room.auction["unsold"]  # skipped players come back in the accelerated round


def test_every_player_comes_up_and_unsold_go_round_at_the_end():
    """The main round covers the whole pool, set by set (batters included);
    unsold players are re-auctioned only after every set is done."""
    room = _room(4, pool="legends", squad_min=12, squad_max=15)
    room.start_auction("m1")
    queued = [i["name"] for i in room.auction["queue"]]
    assert len(queued) == len(room.pool["players"])
    assert any(s["name"].startswith("Batters") for s in room.auction["sets"])
    asyncio.run(_auction_until_done(room, 300))
    assert room.auction["round"] == "accelerated" and room.auction["status"] == "done"
    assert any(e["kind"] == "accelerated_start" for e in room.events)


def test_legends_pool_is_relevant_and_priced_by_career():
    pool = load_pool("legends")
    names = {p["name"] for p in pool["players"]}
    assert 280 <= len(names) <= 400
    assert {"V Kohli", "CH Gayle", "SL Malinga", "V Suryavanshi"} <= names
    top = {p["name"] for p in pool["players"] if p["base"] == 200}
    assert "V Kohli" in top


def test_bowler_cap_carried_lineups_and_window_lengths():
    from auction.lineup import MAX_BOWLERS, lineup_problem
    room = _room(2)
    grounds = home_grounds("next")
    guest = room.join("g" * 16, "Guest")["id"]
    room.set_franchise(guest, {"name": "Guest XI", "home": grounds[-1]})
    room.start_auction("m1")
    asyncio.run(_auction_until_done(room, 300))
    room.fill_squads("m1")
    room.end_auction("m1")
    f = room.franchise_of(guest)
    auto = room.auto(f)
    assert len(auto["bowlers"]) <= 6
    many = {**auto, "bowlers": auto["xi"][:MAX_BOWLERS + 1]}
    assert "at most" in (lineup_problem(many, f["players"], room.pool["by_name"], room.settings) or "")
    room.generate_fixtures("m1")
    m = room.next_fixture()
    room.open_window(m)
    first = room.season["window"]["deadline"] - time.time()
    assert abs(first - room.settings.lineup_window_first) < 2
    if guest_side := (f["id"] in (m["home"], m["away"])):
        room.set_lineup(guest, auto, m["id"])
        assert f["lineup"]["xi"] == auto["xi"]  # carried into the next match
    m["status"] = "done"
    room.season["window"] = None
    m2 = room.next_fixture()
    room.open_window(m2)
    assert abs(room.season["window"]["deadline"] - time.time() - room.settings.lineup_window) < 2
