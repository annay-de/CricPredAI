"""CricPredAI auction server: FastAPI with WebSockets.

    uvicorn auction.server:app --host 0.0.0.0 --port 8080

Each room is an actor (auction/room.py). This module wires it to the network:
the clock, AI managers, the season runner, saving, and the HTTP routes.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import random
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from auction import ai as ai_mod
from auction.room import (
    LIVE_OVER,
    MANAGED_WINDOW,
    SIM_SLOTS,
    Room,
    RoomError,
    load_pool,
    new_code,
    seed_for,
)
from auction.season import STAGE_LABELS
from auction.store import Store
from simulator import bowling_quota

STATIC = Path(__file__).resolve().parent / "static"
KEEP_DAYS = 30
MAX_ROOMS = 300


class Hub:
    def __init__(self):
        self.store: Optional[Store] = None
        self.rooms: dict[str, Room] = {}
        self.save_locks: dict[str, asyncio.Lock] = {}
        self.ai_pending: dict[str, dict] = {}
        self.runners: dict[str, asyncio.Task] = {}
        self.clock: Optional[asyncio.Task] = None

    # ------------------------------------------------------------ lifecycle

    async def start(self):
        self.store = await asyncio.to_thread(Store)
        for data in await asyncio.to_thread(self.store.rooms, time.time() - KEEP_DAYS * 86400):
            try:
                room = Room.restore(data)
                self.rooms[room.code] = room
            except Exception as exc:  # a broken snapshot must not stop the server
                print("could not restore room", data.get("code"), exc)
        self.clock = asyncio.create_task(self.run_clock())

    async def stop(self):
        if self.clock:
            self.clock.cancel()
        for code in list(self.rooms):
            await self.save(self.rooms[code])

    async def get(self, code: str) -> Room:
        code = code.upper()
        room = self.rooms.get(code)
        if room:
            return room
        data = await asyncio.to_thread(self.store.room, code)
        if not data:
            raise HTTPException(404, "no such room")
        room = Room.restore(data)
        self.rooms[code] = room
        return room

    # -------------------------------------------------------------- saving

    async def save(self, room: Room):
        lock = self.save_locks.setdefault(room.code, asyncio.Lock())
        async with lock:
            async with room.lock:
                if not room.events and not room.matches:
                    return
                # serialise here, under the lock, so the room cannot change mid-copy
                snapshot, events, matches = json.dumps(room.snapshot()), room.events, room.matches
                room.events, room.matches = [], {}
            try:
                await asyncio.to_thread(self.store.save, room.code, room.phase, snapshot, events, matches)
            except Exception as exc:
                print("save failed", room.code, exc)
                async with room.lock:  # keep them for the next attempt
                    room.events = events + room.events
                    room.matches = {**matches, **room.matches}

    # -------------------------------------------------------------- pushing

    async def broadcast(self, room: Room):
        dead = []
        for member_id, sockets in list(room.sockets.items()):
            view = room.view(member_id)
            text = json.dumps({"type": "state", **view})
            for ws in list(sockets):
                try:
                    await ws.send_text(text)
                except Exception:
                    dead.append((member_id, ws))
        for member_id, ws in dead:
            room.sockets.get(member_id, set()).discard(ws)
        asyncio.create_task(self.save(room))
        self.schedule_ai(room)

    async def changed(self, room: Room):
        await self.broadcast(room)

    # ---------------------------------------------------------------- clock

    async def run_clock(self):
        while True:
            await asyncio.sleep(0.1)
            for room in list(self.rooms.values()):
                if room.phase != "auction":
                    continue
                async with room.lock:
                    moved = room.tick()
                if moved:
                    await self.broadcast(room)

    # ------------------------------------------------------------------- AI

    def schedule_ai(self, room: Room):
        if room.phase != "auction" or room.auction["status"] != "running" or not room.auction["lot"]:
            return
        lot = room.auction["lot"]
        pending = self.ai_pending.setdefault(room.code, {})
        rtm = room.auction.get("rtm")
        if rtm:
            for f in room.ai_bidders():
                key = ("rtm", lot["number"], rtm["stage"])
                if pending.get(f["id"]) == key or not room.ai_rtm(f):
                    continue
                pending[f["id"]] = key
                asyncio.create_task(self.ai_rtm(room, f["id"], key))
            return
        for f in room.ai_bidders():
            key = (lot["number"], lot["bid"])
            if pending.get(f["id"]) == key:
                continue
            want = room.ai_wants(f)
            if not want:
                continue
            pending[f["id"]] = key
            rng = random.Random(seed_for(room.code, f"delay:{f['id']}:{lot['number']}:{lot['bid']}"))
            leader = room.franchises.get(lot["leader"]) if lot["leader"] else None
            against_ai = bool(leader and (leader["ai"] or leader["autopilot"]))
            asyncio.create_task(self.ai_bid(room, f["id"], want, ai_mod.delay(f, rng, against_ai)))

    async def ai_rtm(self, room: Room, fid: str, key: tuple):
        await asyncio.sleep(1.5 + random.random() * 2)
        async with room.lock:
            f = room.franchises.get(fid)
            rtm = room.auction.get("rtm")
            if not f or not rtm or ("rtm", room.auction["lot"]["number"], rtm["stage"]) != key:
                return
            decision = room.ai_rtm(f)
            if not decision:
                return
            try:
                room.rtm_action(None, fid, decision[0], decision[1])
            except RoomError:
                return
        await self.broadcast(room)

    async def ai_bid(self, room: Room, fid: str, want: tuple, wait: float):
        await asyncio.sleep(wait)
        async with room.lock:
            f = room.franchises.get(fid)
            again = room.ai_wants(f) if f else None
            if not again or again[0] != want[0]:
                return
            try:
                room.bid(None, fid, again[1], again[0], f"ai-{fid}-{again[0]}-{again[1]}")
            except RoomError:
                return
        await self.broadcast(room)

    # --------------------------------------------------------------- season

    def start_runner(self, room: Room, all_matches: bool):
        task = self.runners.get(room.code)
        if task and not task.done():
            raise RoomError("matches are already being played")
        room.season["running"] = True
        self.runners[room.code] = asyncio.create_task(self.run_season(room, all_matches))

    async def run_season(self, room: Room, all_matches: bool):
        try:
            while True:
                async with room.lock:
                    if not room.season["running"] or room.phase != "season":
                        break
                    m = room.next_fixture()
                    if not m:
                        break
                    room.open_window(m)
                await self.broadcast(room)
                last_push = time.time()
                while True:
                    await asyncio.sleep(0.25)
                    async with room.lock:
                        if not room.season["running"]:
                            # Stopped before the lineups locked: the match waits.
                            room.season["window"] = None
                            m["status"] = "scheduled"
                            spec = None
                            break
                        if room.window_done():
                            # From here the match is fixed: nobody, the host
                            # included, can change it.
                            room.season["window"] = None
                            spec = room.prepare_match(m)
                            m["status"] = "live"
                            room.log("match_start", None, match=m["id"], toss=spec["toss_winner"],
                                     decision=spec["decision"], seed=spec["seed"])
                            break
                    if time.time() - last_push > 5:
                        last_push = time.time()
                        await self.broadcast(room)
                await self.broadcast(room)
                if spec is None:
                    break
                mode = room.settings.match_mode
                if mode == "managed":
                    result = await self.managed(room, m, spec)
                else:
                    async with SIM_SLOTS:
                        result = await asyncio.to_thread(Room.simulate, spec)
                    if mode == "live":
                        await self.reveal(room, m, result)
                async with room.lock:
                    room.season["live"] = None
                    room.season["managed"] = None
                    room.finish_match(m, result)
                await self.broadcast(room)
                if not all_matches:
                    break
                async with room.lock:
                    more = room.next_fixture() is not None and room.season["running"]
                    if more:  # nobody's next window starts until the host says so
                        room.season["await_next"] = True
                await self.broadcast(room)
                while more:
                    await asyncio.sleep(0.25)
                    if not room.season.get("await_next") or not room.season["running"]:
                        break
                async with room.lock:
                    room.season["await_next"] = False
        except Exception as exc:
            print("season runner stopped", room.code, repr(exc))
            async with room.lock:
                for m in room.season["fixtures"]:
                    if m["status"] in {"live", "lineups"}:
                        m["status"] = "scheduled"
                room.season["window"] = None
                room.season["live"] = None
                room.season["managed"] = None
                room.log("runner_error", None, error=str(exc)[:200])
        finally:
            async with room.lock:
                room.season["running"] = False
            await self.broadcast(room)

    @staticmethod
    def partial(result: dict, innings: int, overs: int) -> dict:
        """What has happened up to `overs` complete overs of `innings` (0 or 1)."""
        shown = []
        for i, inn in enumerate(result["innings"]):
            if i > innings:
                break
            limit = 99 if i < innings else overs
            balls = [b for b in inn["balls"] if b["over"] < limit]
            last = balls[-1] if balls else None
            legal = sum(1 for b in balls if b["extra_type"] not in {"wides", "noballs"})
            shown.append({
                "team": inn["team"], "opponent": inn["opponent"], "target": inn["target"],
                "runs": last["score"] if last else 0, "wickets": last["wickets"] if last else 0,
                "overs": f"{legal // 6}.{legal % 6}",
                "over_summary": [o for o in inn["over_summary"] if o["over"] <= limit],
                "recent": balls[-12:],
                "complete": i < innings or limit >= 20 or len(balls) == len(inn["balls"]),
            })
        return {"innings": shown}

    async def reveal(self, room: Room, m: dict, result: dict):
        for innings in (0, 1):
            total = len(result["innings"][innings]["over_summary"]) + 1
            for over in range(1, min(20, total) + 1):
                async with room.lock:
                    room.season["live"] = {"match": m["id"], **self.partial(result, innings, over)}
                await self.broadcast(room)
                await asyncio.sleep(LIVE_OVER)
                if room.season.pop("skip", False):
                    return

    async def managed(self, room: Room, m: dict, spec: dict) -> dict:
        overrides: dict = {1: {"bat": {}, "bowl": {"plan": {}}}, 2: {"bat": {}, "bowl": {"plan": {}}}}
        async with SIM_SLOTS:
            result = await asyncio.to_thread(Room.simulate, spec, overrides)
        for innings in (0, 1):
            inn_no = innings + 1
            over = 0
            while over < 20:
                inn = result["innings"][innings]
                done_overs = len(inn["over_summary"])
                if over > done_overs:  # innings over
                    break
                shown = self.partial(result, innings, over)
                wickets = shown["innings"][innings]["wickets"]
                bat_f, bowl_f = room.franchises[inn["team"]], room.franchises[inn["opponent"]]
                humans = [f["id"] for f in (bat_f, bowl_f) if not f["ai"] and not f["autopilot"]]
                used = {}
                for o in inn["over_summary"][:over]:
                    used[o["bowler"]] = used.get(o["bowler"], 0) + 1
                last = inn["over_summary"][over - 1]["bowler"] if over > 0 else None
                state = {"match": m["id"], "innings": inn_no, "over": over + 1, "batting": bat_f["id"],
                         "bowling": bowl_f["id"], "order": list(inn["order"]), "fixed": min(11, wickets + 2),
                         "pool": list(inn["pool"]), "used": used, "last": last, "quota": bowling_quota(20),
                         "planned": dict(overrides[inn_no]["bowl"]["plan"]).get(over),
                         "waiting": humans, "deadline": time.time() + MANAGED_WINDOW}
                async with room.lock:
                    room.season["live"] = {"match": m["id"], **shown}
                    room.season["managed"] = state
                    room.season["managed_overrides"] = overrides
                await self.broadcast(room)
                waited = 0.0
                while humans and waited < MANAGED_WINDOW:
                    await asyncio.sleep(0.25)
                    waited += 0.25
                    if not room.season.get("managed") or not room.season["managed"]["waiting"]:
                        break
                # pin what has happened and re-run with the decisions
                for o in inn["over_summary"][:over]:
                    overrides[inn_no]["bowl"]["plan"][o["over"] - 1] = o["bowler"]
                async with SIM_SLOTS:
                    result = await asyncio.to_thread(Room.simulate, spec, overrides)
                over += 1
            # the whole innings is now fixed
            for o in result["innings"][innings]["over_summary"]:
                overrides[inn_no]["bowl"]["plan"][o["over"] - 1] = o["bowler"]
        return result

    def managed_action(self, room: Room, member_id: str, data: dict):
        state = room.season.get("managed")
        overrides = room.season.get("managed_overrides")
        f = room.franchise_of(member_id)
        if not state or not f or overrides is None:
            raise RoomError("no decision is open")
        inn_no = state["innings"]
        kind = data.get("type")
        if kind == "managed_order":
            if f["id"] != state["batting"]:
                raise RoomError("only the batting side sets the order")
            order = list(data.get("order") or [])
            if sorted(order) != sorted(state["order"]) or order[: state["fixed"]] != state["order"][: state["fixed"]]:
                raise RoomError("only batters not yet in can move")
            overrides[inn_no]["bat"]["order"] = order
            state["order"] = order
        elif kind == "managed_bowler":
            if f["id"] != state["bowling"]:
                raise RoomError("only the fielding side picks the bowler")
            bowler = data.get("bowler")
            over = int(data.get("over", state["over"])) - 1
            if bowler not in state["pool"]:
                raise RoomError("pick a bowler from the bowling options")
            if over == state["over"] - 1:
                if bowler == state["last"]:
                    raise RoomError("a bowler cannot bowl two overs in a row")
                if state["used"].get(bowler, 0) >= state["quota"]:
                    raise RoomError("that bowler has bowled the full quota")
                state["planned"] = bowler
            if over < state["over"] - 1 or over > 19:
                raise RoomError("that over has gone")
            overrides[inn_no]["bowl"]["plan"][over] = bowler
        elif kind == "managed_ready":
            state["waiting"] = [x for x in state["waiting"] if x != f["id"]]
        room.log(kind, member_id, match=state["match"], data={k: v for k, v in data.items() if k != "type"})


hub = Hub()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await hub.start()
    yield
    await hub.stop()


# The auction's API and socket, mounted at the root by the standalone app
# below and under /auction by the main site (web/server.py).
router = APIRouter()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

@router.get("/health")
async def health():
    return {"ok": True, "rooms": len(hub.rooms)}


@router.post("/api/rooms")
async def create_room(body: dict):
    if len(hub.rooms) >= MAX_ROOMS:
        raise HTTPException(503, "the server is full; try again later")
    token = str(body.get("token") or "")[:64]
    if len(token) < 16:
        raise HTTPException(400, "missing device token")
    code = new_code(set(hub.rooms))
    room = Room(code, str(body.get("name") or "Auction room"))
    pool = body.get("pool")
    if pool in {"next", "legends", "mini2027"}:
        room.settings.pool = pool
    if body.get("auction_type") in {"mega", "mini"}:
        room.settings.auction_type = body["auction_type"]
    if room.settings.pool == "mini2027":
        room.settings.auction_type = "mini"
    room.settings.listed = bool(body.get("public", False))
    room.join(token, str(body.get("player") or "Host"))
    hub.rooms[code] = room
    await hub.save(room)
    return {"code": code}


@router.get("/api/open-rooms")
async def open_rooms():
    """Public rooms anyone can join: waiting in the lobby, or mid-auction with
    a free place or an AI franchise to take over."""
    rows = []
    for room in list(hub.rooms.values()):
        s = room.settings
        if room.closed or not s.listed or s.password or room.locked or room.phase not in ("lobby", "auction"):
            continue
        free_ai = sum(1 for f in room.franchises.values() if f["ai"] and not f.get("owner"))
        places = s.max_franchises - len(room.franchises)
        if room.phase == "auction" and not free_ai and (places <= 0 or room.auction.get("status") in ("done", "closed")):
            continue
        if room.phase == "lobby" and places <= 0 and not free_ai:
            continue
        people = sum(1 for m in room.members.values() if room.sockets.get(m["id"]))
        if not people:
            continue  # nobody there: an abandoned room is not worth joining
        host = room.members.get(room.host or "", {}).get("name", "")
        rows.append({"code": room.code, "name": room.name, "host": host, "phase": room.phase,
                     "pool": s.pool, "auction_type": s.auction_type, "franchises": len(room.franchises),
                     "max": s.max_franchises, "free_ai": free_ai, "places": max(0, places), "online": people})
    rows.sort(key=lambda r: (r["phase"] != "lobby", -r["online"]))
    return {"rooms": rows[:40], "waiting": sum(1 for r in rows if r["phase"] == "lobby")}


@router.delete("/api/admin/rooms/{code}")
async def admin_delete_room(code: str, x_admin_token: str = Header(default="")):
    """Remove a room for good: from memory and from the database. Only with
    the ADMIN_TOKEN set on the server."""
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected or not secrets.compare_digest(x_admin_token, expected):
        raise HTTPException(403, "not allowed")
    code = code.upper()
    room = hub.rooms.pop(code, None)
    if room:
        for sockets in list(room.sockets.values()):
            for ws in list(sockets):
                try:
                    await ws.send_text(json.dumps({"type": "fatal", "message": "this room was removed"}))
                    await ws.close()
                except Exception:
                    pass
    removed = await asyncio.to_thread(hub.store.delete, code)
    if not room and not removed:
        raise HTTPException(404, "no such room")
    return {"removed": code}


@router.get("/api/identities")
async def identities():
    """The ten IPL sides people can play as, before a room exists."""
    from auction.room import IPL_IDENTITIES
    return [{"name": n, "short": sh, "colours": c, "home": h} for n, sh, c, h in IPL_IDENTITIES]


@router.get("/api/rooms/{code}")
async def room_info(code: str):
    room = await hub.get(code)
    return {"code": room.code, "name": room.name, "phase": room.phase, "locked": room.locked,
            "password": bool(room.settings.password), "spectators": room.settings.spectators,
            "franchises": len(room.franchises), "max": room.settings.max_franchises}


@router.get("/api/rooms/{code}/sets")
async def room_sets(code: str):
    room = await hub.get(code)
    return JSONResponse({"sets": room.sets_view()}, headers={"Cache-Control": "no-cache"})


@router.get("/api/rooms/{code}/pool")
async def room_pool(code: str):
    room = await hub.get(code)
    pool = load_pool(room.settings.pool)
    keep = {"name", "role", "hand", "bowling", "country", "overseas", "age", "base", "records",
            "official_name", "new", "set", "list_no", "retained_by", "retained_price"}
    from player_names import full_name
    from auction.lineup import captaincy
    led = captaincy()
    players = [{**{k: v for k, v in p.items() if k in keep}, "full_name": p.get("official_name") or full_name(p["name"]),
                "captained": led.get(p["name"], 0)} for p in pool["players"]]
    return JSONResponse({"pool": room.settings.pool, "label": pool["label"], "latest_season": pool["latest_season"],
                         "players": players},
                        headers={"Cache-Control": "public, max-age=300"})


async def match_result(room: Room, match_id: str) -> dict:
    if match_id not in room.match_cache:
        stored = await asyncio.to_thread(hub.store.matches, room.code)
        room.match_cache.update(stored)
    if match_id not in room.match_cache:
        raise HTTPException(404, "that match has not been played")
    return room.match_cache[match_id]


@router.get("/api/rooms/{code}/matches/{match_id}")
async def match_detail(code: str, match_id: str):
    room = await hub.get(code)
    return await match_result(room, match_id)


@router.get("/api/rooms/{code}/events")
async def events(code: str):
    room = await hub.get(code)
    await hub.save(room)
    return await asyncio.to_thread(hub.store.events, room.code)


@router.get("/api/rooms/{code}/export.json")
async def export_json(code: str):
    room = await hub.get(code)
    await hub.save(room)
    async with room.lock:
        snapshot = json.loads(json.dumps(room.snapshot()))  # a copy: never touch the live room
    for m in snapshot["members"].values():
        m.pop("token", None)
    snapshot["settings"]["password"] = bool(snapshot["settings"]["password"])
    payload = {"room": snapshot, "matches": await asyncio.to_thread(hub.store.matches, room.code),
               "events": await asyncio.to_thread(hub.store.events, room.code)}
    for e in payload["events"]:
        e.pop("token", None)
    return Response(json.dumps(payload), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="cricpredai-{room.code}.json"'})


@router.get("/api/rooms/{code}/export/{kind}.csv")
async def export_csv(code: str, kind: str):
    room = await hub.get(code)
    names = {fid: f["name"] for fid, f in room.franchises.items()}
    out = io.StringIO()
    w = csv.writer(out)
    if kind == "ledger":
        w.writerow(["player", "franchise", "price_lakh"])
        for player, sale in room.auction["sold"].items():
            w.writerow([player, names.get(sale["franchise"]), sale["price"]])
    elif kind == "standings":
        w.writerow(["position", "franchise", "played", "won", "lost", "no_result", "points", "nrr"])
        for r in room.season["table"]:
            w.writerow([r["position"], names.get(r["team"]), r["played"], r["won"], r["lost"], r["no_result"], r["points"], r["nrr"]])
    elif kind == "matches":
        w.writerow(["match", "stage", "home", "away", "venue", "winner", "margin", "summary", "player_of_match"])
        for m in room.season["fixtures"]:
            res = m.get("result") or {}
            w.writerow([m["id"], STAGE_LABELS.get(m["stage"], m["stage"]), names.get(m["home"]), names.get(m["away"]),
                        m["venue"], names.get(res.get("winner"), res.get("winner")), res.get("margin"), m.get("summary"),
                        res.get("player_of_match")])
    elif kind == "players":
        from auction import season as season_mod
        owner = {n: fid for fid, f in room.franchises.items() for n in f["players"]}
        stats = season_mod.player_stats(room.season["fixtures"], owner)
        cols = ["player", "team", "matches", "runs", "balls", "sr", "average", "fours", "sixes", "high",
                "wickets", "bowl_balls", "conceded", "economy", "best", "impact", "pom"]
        w.writerow(cols)
        for r in sorted(stats.values(), key=lambda r: -r["impact"]):
            w.writerow([names.get(r[c], r[c]) if c == "team" else r[c] for c in cols])
    else:
        raise HTTPException(404, "unknown export")
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="cricpredai-{room.code}-{kind}.csv"'})


@router.get("/api/my-rooms")
async def my_rooms(token: str):
    found = []
    for room in hub.rooms.values():
        if any(m["token"] == token for m in room.members.values()):
            found.append({"code": room.code, "name": room.name, "phase": "closed" if room.closed else room.phase, "created": room.created,
                          "champion": room.franchises.get(room.season.get("champion") or "", {}).get("name")})
    return sorted(found, key=lambda r: -r["created"])


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

HOST_ACTIONS = {
    "settings": lambda r, m, d: r.change_settings(m, d.get("changes") or {}),
    "add_ai": lambda r, m, d: r.add_ai(m, d.get("level")),
    "fill_ai": lambda r, m, d: r.fill_ai(m),
    "close_room": lambda r, m, d: r.close(m),
    "remove_franchise": lambda r, m, d: r.remove_franchise(m, d.get("franchise")),
    "kick": lambda r, m, d: r.kick(m, d.get("member")),
    "transfer_host": lambda r, m, d: r.transfer_host(m, d.get("member")),
    "lock": lambda r, m, d: (r.require_host(m), setattr(r, "locked", bool(d.get("locked"))), r.log("lock", m, locked=bool(d.get("locked")))),
    "start_auction": lambda r, m, d: r.start_auction(m),
    "pause": lambda r, m, d: r.pause(m),
    "resume": lambda r, m, d: r.resume(m),
    "skip": lambda r, m, d: r.skip(m),
    "skip_set": lambda r, m, d: r.propose_skip_set(m),
    "cancel_skip_vote": lambda r, m, d: r.cancel_skip_vote(m),
    "accelerated": lambda r, m, d: r.accelerated(m),
    "fill_squads": lambda r, m, d: r.fill_squads(m),
    "end_auction": lambda r, m, d: r.end_auction(m),
    "fixtures": lambda r, m, d: r.generate_fixtures(m),
    "window_extend": lambda r, m, d: r.extend_window(m, d.get("seconds", 30)),
    "window_close": lambda r, m, d: r.close_window(m),
}
MEMBER_ACTIONS = {
    "franchise": lambda r, m, d: r.set_franchise(m, d.get("identity") or {}),
    "takeover": lambda r, m, d: r.take_over(m, str(d.get("franchise") or "")),
    "ready": lambda r, m, d: (r.members[m].__setitem__("ready", bool(d.get("ready"))), r.log("ready", m, ready=bool(d.get("ready")))),
    "autopilot": lambda r, m, d: r.set_autopilot(m, d.get("franchise"), d.get("on")),
    "nominate": lambda r, m, d: r.nominate(m, d.get("players") or []),
    "vote_skip": lambda r, m, d: r.vote_skip_set(m, bool(d.get("yes"))),
    "lineup": lambda r, m, d: r.set_lineup(m, d.get("lineup") or {}, d.get("match")),
    "watch": lambda r, m, d: r.members[m].__setitem__("watchlist", [str(x) for x in (d.get("players") or [])][:100]),
}


@router.websocket("/ws/{code}")
async def socket(ws: WebSocket, code: str):
    await ws.accept()
    try:
        room = await hub.get(code)
    except HTTPException:
        await ws.send_text(json.dumps({"type": "fatal", "message": "no such room"}))
        await ws.close()
        return
    member_id = None
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=20))
        token = str(hello.get("token") or "")[:64]
        if len(token) < 16:
            raise RoomError("missing device token")
        async with room.lock:
            member = room.join(token, str(hello.get("name") or ""), str(hello.get("password") or ""))
            member_id = member["id"]
            member["connected"] = True
            room.sockets.setdefault(member_id, set()).add(ws)
        await hub.broadcast(room)
        window, count = time.time(), 0
        while True:
            data = json.loads(await ws.receive_text())
            now = time.time()
            if now - window > 1:
                window, count = now, 0
            count += 1
            if count > 30:
                continue  # too many messages in a second
            kind = data.get("type")
            ref = data.get("ref")
            try:
                if kind == "bid":
                    async with room.lock:
                        f = room.franchise_of(member_id)
                        if not f:
                            raise RoomError("spectators cannot bid")
                        room.bid(member_id, f["id"], int(data.get("amount", 0)), int(data.get("lot", 0)),
                                 str(data.get("client_id") or "")[:64])
                elif kind == "rtm":
                    async with room.lock:
                        f = room.franchise_of(member_id)
                        if not f:
                            raise RoomError("spectators cannot decide")
                        room.rtm_action(member_id, f["id"], str(data.get("action")), data.get("amount"))
                elif kind == "chat":
                    async with room.lock:
                        room.chat(member_id, data.get("text", ""))
                elif kind in HOST_ACTIONS:
                    async with room.lock:
                        problems = HOST_ACTIONS[kind](room, member_id, data)
                    if kind == "settings" and problems:
                        await ws.send_text(json.dumps({"type": "error", "message": "; ".join(problems), "ref": ref}))
                elif kind in MEMBER_ACTIONS:
                    async with room.lock:
                        MEMBER_ACTIONS[kind](room, member_id, data)
                elif kind in {"play_next", "play_all"}:
                    async with room.lock:
                        room.require_host(member_id)
                        if room.phase != "season" or not room.season["generated"]:
                            raise RoomError("generate the fixtures first")
                        hub.start_runner(room, kind == "play_all")
                elif kind == "stop":
                    async with room.lock:
                        room.require_host(member_id)
                        room.season["running"] = False
                        room.log("stop", member_id)
                elif kind == "next_match":
                    async with room.lock:
                        room.require_host(member_id)
                        room.season["await_next"] = False
                        room.log("next_match", member_id)
                elif kind == "skip_live":
                    async with room.lock:
                        room.require_host(member_id)
                        room.season["skip"] = True
                elif kind in {"managed_order", "managed_bowler", "managed_ready"}:
                    async with room.lock:
                        hub.managed_action(room, member_id, data)
                elif kind == "ping":
                    await ws.send_text(json.dumps({"type": "pong", "ref": ref}))
                    continue
                else:
                    raise RoomError("unknown action")
                await ws.send_text(json.dumps({"type": "ok", "ref": ref}))
                await hub.broadcast(room)
            except RoomError as exc:
                await ws.send_text(json.dumps({"type": "error", "message": str(exc), "ref": ref}))
            except (TypeError, ValueError, KeyError) as exc:
                await ws.send_text(json.dumps({"type": "error", "message": "that request was not understood", "ref": ref}))
    except RoomError as exc:
        try:
            await ws.send_text(json.dumps({"type": "fatal", "message": str(exc)}))
        except Exception:
            pass
    except (WebSocketDisconnect, asyncio.TimeoutError, json.JSONDecodeError, RuntimeError):
        pass
    finally:
        if member_id:
            async with room.lock:
                sockets = room.sockets.get(member_id, set())
                sockets.discard(ws)
                if not sockets:
                    room.members[member_id]["connected"] = False
            await hub.broadcast(room)


def index_html(base: str = "") -> str:
    """The auction page, with its address prefix for the client."""
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    return page.replace('data-base=""', f'data-base="{base}"').replace('="/static/', f'="{base}/static/')


app = FastAPI(title="CricPredAI auction", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/assets", StaticFiles(directory=STATIC.parent.parent / "static"), name="assets")
app.include_router(router)


@app.get("/")
@app.get("/r/{code}")
async def index(code: str = ""):
    return Response(index_html(), media_type="text/html", headers={"Cache-Control": "no-cache"})
