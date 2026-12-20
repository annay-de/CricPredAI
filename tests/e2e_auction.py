"""End-to-end run of a whole room against a live server: lobby, auction with
AI and human bids, lineup windows, a season with playoffs, awards, exports.

    python tests/e2e_auction.py --url http://localhost:8080

Not part of the pytest suite (it needs a running server and takes minutes).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import time

import httpx
import websockets


class Client:
    def __init__(self, base: str, code: str, name: str):
        self.base, self.code, self.name = base, code, name
        self.token = secrets.token_hex(16)
        self.state = None
        self.ref = 0
        self.replies: dict = {}
        self.errors: list = []

    async def connect(self, token=None):
        if token:
            self.token = token
        url = self.base.replace("http", "ws") + f"/ws/{self.code}"
        self.ws = await websockets.connect(url, max_size=2**24)
        await self.ws.send(json.dumps({"token": self.token, "name": self.name}))
        self.reader = asyncio.create_task(self.read())

    async def read(self):
        try:
            async for text in self.ws:
                msg = json.loads(text)
                if msg["type"] == "state":
                    self.state = msg
                elif msg.get("ref"):
                    self.replies[msg["ref"]] = msg
                    if msg["type"] == "error":
                        self.errors.append(msg["message"])
        except websockets.ConnectionClosed:
            pass

    async def send(self, kind: str, **data) -> dict:
        self.ref += 1
        ref = f"r{self.ref}"
        await self.ws.send(json.dumps({"type": kind, "ref": ref, **data}))
        for _ in range(200):
            if ref in self.replies:
                return self.replies.pop(ref)
            await asyncio.sleep(0.05)
        raise TimeoutError(kind)


async def until(predicate, timeout: float, what: str):
    start = time.time()
    while time.time() - start < timeout:
        if predicate():
            return
        await asyncio.sleep(0.2)
    raise TimeoutError(what)


def check_invariants(state: dict, settings: dict):
    sold = state["auction"]["sold"]
    owned = {}
    for f in state["franchises"]:
        spent = sum(p["price"] for p in f["players"])
        assert f["purse"] == settings["purse"] - spent, f"purse mismatch for {f['name']}"
        assert f["purse"] >= 0
        assert f["size"] <= settings["squad_max"]
        assert f["overseas"] <= settings["overseas_max"]
        for p in f["players"]:
            assert p["name"] not in owned, f"{p['name']} sold twice"
            owned[p["name"]] = f["id"]
            assert sold[p["name"]]["franchise"] == f["id"]
    assert set(owned) == set(sold)


async def main(base: str, mode: str):
    async with httpx.AsyncClient(base_url=base, timeout=30) as http:
        host = Client(base, "", "Asha")
        r = await http.post("/api/rooms", json={"name": "Test room", "player": "Asha", "token": host.token})
        code = r.json()["code"]
        host.code = code
        await host.connect()
        guest = Client(base, code, "Ravi")
        await guest.connect()
        await until(lambda: host.state and guest.state, 10, "first state")
        grounds = host.state["grounds"]
        assert (await host.send("franchise", identity={"name": "Asha XI", "short": "ASH", "colours": ["#2f6df6", "#f5b942"],
                                                       "emblem": "star", "home": grounds[0]}))["type"] == "ok"
        assert (await guest.send("franchise", identity={"name": "Ravi XI", "short": "RAV", "home": grounds[1]}))["type"] == "ok"
        dup = await guest.send("franchise", identity={"name": "Asha XI", "home": grounds[2]})
        assert dup["type"] == "error", "duplicate names must be refused"
        assert (await guest.send("start_auction"))["type"] == "error", "only the host starts"
        for _ in range(2):
            assert (await host.send("add_ai"))["type"] == "ok"
        changes = {"squad_min": 12, "squad_max": 14, "timer": 5, "timer_bid": 3, "timer_fast": 3, "main_list": 30,
                   "lineup_window": 10, "match_mode": mode, "format": "single", "playoffs": "four", "purse": 6000}
        assert (await host.send("settings", changes=changes))["type"] == "ok"
        await until(lambda: host.state["room"]["settings"]["squad_max"] == 14, 5, "settings")
        assert (await host.send("start_auction"))["type"] == "ok"
        settings = host.state["room"]["settings"]
        print("auction started", code)

        # Bid from both people whenever they can; retry the same bid id to test idempotency.
        bids = 0
        start = time.time()
        while time.time() - start < 900:
            st = host.state
            a = st["auction"]
            if a["status"] in {"main_done", "done"}:
                break
            lot = a["lot"]
            if lot and a["status"] == "running":
                for client in (host, guest):
                    me = next(f for f in client.state["franchises"] if f["id"] == client.state["you"]["franchise"])
                    if lot["leader"] != me["id"] and lot["next_bid"] <= min(me["max_bid"] or 0, 400) and lot["base"] >= 100:
                        cid = f"{client.name}-{lot['number']}-{lot['next_bid']}"
                        reply = await client.send("bid", amount=lot["next_bid"], lot=lot["number"], client_id=cid)
                        if reply["type"] == "ok":
                            bids += 1
                            await client.send("bid", amount=lot["next_bid"], lot=lot["number"], client_id=cid)
                        break
            check_invariants(host.state, settings)
            await asyncio.sleep(0.3)
        print("main round done", round(time.time() - start), "s,", bids, "human bids,",
              len(host.state["auction"]["sold"]), "sold")
        if host.state["auction"]["status"] == "main_done":
            # pause and resume once during the accelerated round
            await host.send("accelerated")
            await asyncio.sleep(1.5)
            await host.send("pause")
            paused = host.state["auction"]["status"]
            reply = await guest.send("bid", amount=1, lot=0, client_id="x")
            assert reply["type"] == "error"
            await host.send("resume")
            print("pause check", paused)
            await until(lambda: host.state["auction"]["status"] in {"done", "main_done"}, 900, "accelerated round")
        check_invariants(host.state, settings)
        end = await host.send("end_auction")
        if end["type"] == "error":
            print("end refused:", end["message"], "-> filling squads")
            assert (await host.send("fill_squads"))["type"] == "ok"
            assert (await host.send("end_auction"))["type"] == "ok"
        await until(lambda: host.state["room"]["phase"] == "season", 10, "season phase")
        check_invariants(host.state, settings)
        for f in host.state["franchises"]:
            print(f"  {f['name']}: {f['size']} players, {f['overseas']} overseas, {f['purse']} lakh left")

        # Lineups: defaults are hidden from the other person.
        assert host.state["lineup"]["default"] and len(host.state["lineup"]["default"]["xi"]) == 11
        assert "lineup" in guest.state and guest.state["lineup"]["default"]["xi"] != host.state["lineup"]["default"]["xi"]
        assert (await host.send("fixtures"))["type"] == "ok"
        await until(lambda: host.state["season"]["generated"], 5, "fixtures")
        n = len(host.state["season"]["fixtures"])
        assert (await host.send("play_all"))["type"] == "ok"
        submitted_once = False
        windows = 0
        start = time.time()
        managed_moves = 0
        while host.state["room"]["phase"] != "done" and time.time() - start < 3600:
            for client in (host, guest):
                mg = client.state["season"].get("managed")
                mine = client.state["you"]["franchise"]
                if mg and mine in mg["waiting"]:
                    if mg["bowling"] == mine:
                        options = [b for b in mg["pool"] if b != mg["last"] and mg["used"].get(b, 0) < mg["quota"]]
                        if options:
                            r = await client.send("managed_bowler", bowler=options[-1], over=mg["over"])
                            managed_moves += r["type"] == "ok"
                    elif mg["batting"] == mine and len(mg["order"]) - mg["fixed"] >= 2:
                        order = mg["order"][: mg["fixed"]] + list(reversed(mg["order"][mg["fixed"]:]))
                        r = await client.send("managed_order", order=order)
                        managed_moves += r["type"] == "ok"
                    await client.send("managed_ready")
            win = host.state["season"].get("window")
            if win:
                windows += 1 if not submitted_once or win["match"] != submitted_once else 0
                mine = host.state["you"]["franchise"]
                if mine in win["sides"] and mine not in win["submitted"]:
                    lineup = dict(host.state["lineup"]["default"])
                    lineup["xi"] = list(reversed(lineup["xi"]))
                    r = await host.send("lineup", lineup=lineup, match=win["match"])
                    assert r["type"] == "ok", r
                    submitted_once = win["match"]
                    # the guest never sees the host's per-match lineup
                    assert win["match"] not in (guest.state.get("lineup") or {}).get("matches", {}) or \
                        guest.state["lineup"]["matches"][win["match"]]["xi"] != lineup["xi"]
                if guest.state["you"]["franchise"] in win["sides"]:
                    await host.send("window_close")
            await asyncio.sleep(0.5)
        st = host.state
        assert st["room"]["phase"] == "done", "season did not finish"
        print("managed decisions accepted:", managed_moves)
        print("season done in", round(time.time() - start), "s;", len(st["season"]["fixtures"]), "matches (league", n, ")")
        print("champion:", next(f["name"] for f in st["franchises"] if f["id"] == st["season"]["champion"]))
        for a in st["season"]["awards"]:
            print("  ", a["award"], a["player"], a["value"])
        table = st["season"]["table"]
        assert sum(r["played"] for r in table) == 2 * n
        assert sum(r["points"] for r in table) == 2 * n
        played = [m for m in st["season"]["fixtures"] if m["status"] == "done"]
        detail = (await http.get(f"/api/rooms/{code}/matches/{played[-1]['id']}")).json()
        assert len(detail["innings"]) == 2 and detail["win_curve"]
        for kind in ["ledger", "standings", "matches", "players"]:
            r = await http.get(f"/api/rooms/{code}/export/{kind}.csv")
            assert r.status_code == 200 and len(r.text.splitlines()) > 1, kind
        everything = (await http.get(f"/api/rooms/{code}/export.json")).json()
        assert "token" not in json.dumps(everything["room"]["members"])
        kinds = {e["kind"] for e in everything["events"]}
        assert {"bid", "sold", "lineup_window", "match_start", "result", "season_end"} <= kinds, kinds
        seqs = [e["seq"] for e in everything["events"]]
        assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
        # reconnect restores the same franchise
        again = Client(base, code, "Asha")
        await again.connect(token=host.token)
        await until(lambda: again.state, 5, "reconnect")
        assert again.state["you"]["franchise"] == host.state["you"]["franchise"]
        print("errors seen by host:", host.errors[:5])
        print("all checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--mode", default="instant")
    args = parser.parse_args()
    asyncio.run(main(args.url, args.mode))
