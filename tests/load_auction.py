"""Load check: ten people bidding at once in one room.

    python tests/load_auction.py --url http://localhost:8080 --seconds 120

Every client tries to bid the moment each new price appears, so bids collide
constantly. Reports bid round-trip times and checks that no player is sold
twice and every purse adds up.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import statistics
import time

import httpx
import websockets


async def main(base: str, seconds: int, people: int):
    async with httpx.AsyncClient(base_url=base, timeout=30) as http:
        tokens = [secrets.token_hex(16) for _ in range(people)]
        code = (await http.post("/api/rooms", json={"name": "Load", "player": "P0", "token": tokens[0]})).json()["code"]
        sockets, states, latencies, outcomes = [], [None] * people, [], {"ok": 0, "error": 0}
        pending: dict = {}
        grounds = None

        async def reader(i, ws):
            async for text in ws:
                msg = json.loads(text)
                if msg["type"] == "state":
                    states[i] = msg
                elif msg.get("ref") in pending:
                    latencies.append(time.perf_counter() - pending.pop(msg["ref"]))
                    outcomes["ok" if msg["type"] == "ok" else "error"] += 1

        for i, token in enumerate(tokens):
            ws = await websockets.connect(base.replace("http", "ws") + f"/ws/{code}", max_size=2**24)
            await ws.send(json.dumps({"token": token, "name": f"P{i}"}))
            sockets.append(ws)
            asyncio.create_task(reader(i, ws))
        while any(s is None for s in states):
            await asyncio.sleep(0.1)
        grounds = states[0]["grounds"]
        for i, ws in enumerate(sockets):
            await ws.send(json.dumps({"type": "franchise", "ref": f"f{i}", "identity": {"name": f"Team {i}", "home": grounds[i]}}))
        await asyncio.sleep(1)
        await sockets[0].send(json.dumps({"type": "settings", "ref": "s", "changes": {"timer": 5, "timer_bid": 3}}))
        await asyncio.sleep(0.5)
        await sockets[0].send(json.dumps({"type": "start_auction", "ref": "go"}))
        start = time.time()
        sent = 0
        last_seen = [None] * people
        while time.time() - start < seconds:
            for i, ws in enumerate(sockets):
                st = states[i]
                lot = st and st["auction"]["lot"]
                if not lot or st["auction"]["status"] != "running":
                    continue
                key = (lot["number"], lot["bid"])
                me = st["you"]["franchise"]
                if key != last_seen[i] and lot["leader"] != me:
                    last_seen[i] = key
                    ref = f"b{i}-{sent}"
                    sent += 1
                    pending[ref] = time.perf_counter()
                    await ws.send(json.dumps({"type": "bid", "ref": ref, "amount": lot["next_bid"], "lot": lot["number"],
                                              "client_id": f"{i}-{lot['number']}-{lot['next_bid']}"}))
            await asyncio.sleep(0.02)
        await asyncio.sleep(2)
        st = states[0]
        sold = st["auction"]["sold"]
        owned = {}
        for f in st["franchises"]:
            assert f["purse"] == st["room"]["settings"]["purse"] - sum(p["price"] for p in f["players"])
            for p in f["players"]:
                assert p["name"] not in owned
                owned[p["name"]] = f["id"]
        assert set(owned) == set(sold)
        lat = sorted(latencies)
        print(json.dumps({
            "people": people, "seconds": seconds, "bids_sent": sent, "accepted": outcomes["ok"], "refused": outcomes["error"],
            "sold": len(sold), "round_trip_ms_median": round(1000 * statistics.median(lat), 1),
            "round_trip_ms_p95": round(1000 * lat[int(0.95 * (len(lat) - 1))], 1), "round_trip_ms_max": round(1000 * lat[-1], 1),
            "invariants": "hold",
        }, indent=1))
        for ws in sockets:
            await ws.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--people", type=int, default=10)
    args = parser.parse_args()
    asyncio.run(main(args.url, args.seconds, args.people))
