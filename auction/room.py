"""A room: lobby, live auction and season, run as one actor.

Every change to a room happens under its lock, one at a time, and is stamped
with the next sequence number and kept in the room's permanent event log.
The clock, the AI managers and the season runner are tasks that take the
same lock, so bids, hammer falls and matches never interleave.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import re
import secrets
import string
import time
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from auction import ai as ai_mod
from auction import season as season_mod
from auction.lineup import auto_lineup, lineup_problem, toss_default
from auction.match import impact as match_impact
from auction.match import play, team_plan, wicket_cost, win_curve
from auction.models import POOL_LABELS, ROOT, artifacts
from auction.rules import (
    Settings,
    SquadState,
    apply_settings,
    bid_problem,
    max_bid,
    next_bid,
    domestic_needed,
    player_fee,
    pool_can_fill,
)

POOL_DIR = ROOT / "artifacts" / "auction"
COLOURS = ["#2f6df6", "#e5484d", "#f5b942", "#30a46c", "#8e4ec6", "#12a594", "#f76b15", "#d6409f",
           "#0090ff", "#e2e8f0", "#1f2937", "#a18072"]
EMBLEMS = ["circle", "square", "diamond", "triangle", "hexagon", "star", "shield"]
IPL_IDENTITIES = [
    ("Chennai Super Kings", "CSK", ["#f5b942", "#1e3a8a"], "MA Chidambaram Stadium"),
    ("Mumbai Indians", "MI", ["#0090ff", "#f5b942"], "Wankhede Stadium"),
    ("Royal Challengers Bengaluru", "RCB", ["#e5484d", "#1f2937"], "M Chinnaswamy Stadium"),
    ("Kolkata Knight Riders", "KKR", ["#8e4ec6", "#f5b942"], "Eden Gardens"),
    ("Sunrisers Hyderabad", "SRH", ["#f76b15", "#1f2937"], "Rajiv Gandhi International Stadium"),
    ("Rajasthan Royals", "RR", ["#d6409f", "#2f6df6"], "Sawai Mansingh Stadium"),
    ("Delhi Capitals", "DC", ["#2f6df6", "#e5484d"], "Arun Jaitley Stadium"),
    ("Punjab Kings", "PBKS", ["#e5484d", "#e2e8f0"], "Maharaja Yadavindra Singh International Cricket Stadium"),
    ("Gujarat Titans", "GT", ["#1f2937", "#a18072"], "Narendra Modi Stadium"),
    ("Lucknow Super Giants", "LSG", ["#12a594", "#f76b15"], "Ekana Cricket Stadium"),
]
SET_TIERS = [("1", 100, 10**9), ("2", 50, 99), ("3", 0, 49)]
ROLE_SETS = [("batter", "Batters"), ("wicketkeeper", "Wicketkeepers"), ("all-rounder", "All-rounders"),
             ("pace", "Pace"), ("spin", "Spin")]
GAP = 0.35           # seconds between lots; the last result stays on screen above the next player
SKIP_VOTE_WINDOW = 45  # seconds to agree to skip the rest of a set
RTM_WINDOW = 10      # seconds for each right-to-match decision
IPL_NAMES = {name for name, *_ in IPL_IDENTITIES}
PUBLIC_EVENTS = {"join", "franchise", "add_ai", "auction_start", "lot", "bid", "sold", "unsold", "skip", "skip_set", "skip_vote", "skip_vote_failed", "pause", "resume",
                 "rtm_offer", "rtm_use", "rtm_raise", "rtm_decline", "accelerated_start", "main_round_done", "auction_end",
                 "fill", "fixtures", "lineup_window", "window_change", "window_close", "match_start", "result", "season_end", "chat",
                 "host", "kick", "takeover", "room_closed"}
LIVE_OVER = 1.6      # seconds per over in a live match
MANAGED_WINDOW = float(os.environ.get("AUCTION_MANAGED_WINDOW", 25))  # seconds for a decision between overs
LIVE_OVER = float(os.environ.get("AUCTION_LIVE_OVER", LIVE_OVER))
SIM_SLOTS = asyncio.Semaphore(2)  # simulations running at once, across rooms


@lru_cache(maxsize=2)
def load_pool(pool: str) -> dict:
    path = POOL_DIR / f"pool_{pool}.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; run python -m auction.pool --pool {pool}")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["by_name"] = {p["name"]: p for p in data["players"]}
    last = last_teams()
    for p in data["players"]:
        p.setdefault("last_team", last.get(p["name"]))
    return data


@lru_cache(maxsize=1)
def context() -> dict:
    """Run-time facts built by `python -m auction.pool --pool context`."""
    return json.loads((POOL_DIR / "context.json").read_text(encoding="utf-8"))


def last_teams() -> dict:
    """Each player's most recent IPL franchise (for right-to-match cards)."""
    return context()["last_team"]


def home_grounds(pool: str) -> list[str]:
    """Grounds in the model's venue list with at least three IPL matches."""
    grounds = context()["grounds"]
    return grounds.get(pool) or grounds["next"]


HEX = re.compile(r"#[0-9a-fA-F]{6}")
CREST_ID = re.compile(r"[a-z0-9-]{1,40}")


def clean_crest(crest) -> Optional[dict]:
    """A team crest is drawn in the browser from a small spec; keep only
    well-formed fields (unknown ids simply fall back when drawn)."""
    if not isinstance(crest, dict):
        return None
    out = {}
    for key in ("s", "p", "e", "o", "b"):
        value = crest.get(key)
        if not isinstance(value, str) or not CREST_ID.fullmatch(value):
            return None
        out[key] = value
    colours = crest.get("c")
    if not isinstance(colours, list) or len(colours) != 3 or not all(isinstance(c, str) and HEX.fullmatch(c) for c in colours):
        return None
    out["c"] = colours
    for key in ("ec", "oc"):
        value = crest.get(key)
        if not isinstance(value, str) or not HEX.fullmatch(value):
            return None
        out[key] = value
    return out


def new_code(existing) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if code not in existing:
            return code


def seed_for(code: str, key: str) -> int:
    return int(hashlib.sha256(f"{code}:{key}".encode()).hexdigest()[:8], 16)


class RoomError(Exception):
    pass


class Room:
    def __init__(self, code: str, name: str, saver: Optional[Callable] = None):
        self.code = code
        self.name = name[:48] or "Auction room"
        self.created = time.time()
        self.settings = Settings()
        self.phase = "lobby"            # lobby, auction, season, done
        self.locked = False
        self.closed = False             # closed by the host: kept for the record, no longer played
        self.host: Optional[str] = None
        self.members: dict = {}
        self.franchises: dict = {}
        self.auction: dict = self._fresh_auction()
        self.season: dict = {"fixtures": [], "table": [], "champion": None, "awards": [], "stats": {},
                             "running": False, "live": None, "managed": None, "generated": False}
        self.seq = 0
        self.events: list = []          # unsaved events
        self.matches: dict = {}         # unsaved match results
        self.processed: list = []       # recent bid client ids
        self.lock = asyncio.Lock()
        self.sockets: dict = {}         # member id -> set of websockets
        self.tasks: set = set()
        self.saver = saver
        self.rng = random.Random(seed_for(code, "room"))
        self.fair: dict = {}
        self.match_cache: dict = {}     # full results of played matches
        self.activity: list = []        # public feed: bids, sales, chat

    # ------------------------------------------------------------------ state

    @staticmethod
    def _fresh_auction() -> dict:
        return {"status": "idle", "round": "main", "queue": [], "sets": [], "lot": None, "lot_number": 0,
                "sold": {}, "unsold": [], "history": [], "nominations": {}, "reserve": [], "between_until": None, "rtm": None}

    def snapshot(self) -> dict:
        return {
            "code": self.code, "name": self.name, "created": self.created, "settings": asdict(self.settings),
            "phase": self.phase, "locked": self.locked, "closed": self.closed, "host": self.host, "members": self.members,
            "franchises": self.franchises, "auction": self.auction,
            "season": {k: v for k, v in self.season.items() if k not in {"live", "managed", "window", "managed_overrides"}},
            "seq": self.seq, "activity": self.activity[-80:],
        }

    @classmethod
    def restore(cls, data: dict, saver=None) -> "Room":
        room = cls(data["code"], data["name"], saver)
        room.created = data["created"]
        room.settings = Settings(**{k: v for k, v in data["settings"].items() if hasattr(Settings, k)})
        room.phase, room.locked, room.host = data["phase"], data["locked"], data["host"]
        room.closed = bool(data.get("closed", False))
        room.members, room.franchises = data["members"], data["franchises"]
        room.auction = {**cls._fresh_auction(), **data["auction"]}
        room.season.update(data["season"])
        room.season.update(running=False, live=None, managed=None, window=None)
        for m in room.season.get("fixtures", []):
            if m["status"] in {"lineups", "live"}:
                m["status"] = "scheduled"
        room.seq = data["seq"]
        room.activity = data.get("activity", [])
        rtm = room.auction.get("rtm")
        if rtm and rtm.get("ends_at"):
            rtm["remaining"], rtm["ends_at"] = RTM_WINDOW, None
        for m in room.members.values():
            m["connected"] = False
        lot = room.auction.get("lot")
        if room.auction["status"] == "running" and lot:
            room.auction["status"] = "paused"
            lot["remaining"] = max(5.0, lot.get("remaining") or 10.0)
            lot["ends_at"] = None
        if room.phase in {"auction", "season", "done"}:
            room.fair = room._fair_prices()
        return room

    @property
    def pool(self) -> dict:
        return load_pool(self.settings.pool)

    def log(self, kind: str, by: Optional[str] = None, **data) -> dict:
        self.seq += 1
        event = {"seq": self.seq, "at": time.time(), "kind": kind, "by": by, **data}
        self.events.append(event)
        if kind in PUBLIC_EVENTS:
            who = self.members.get(by, {}).get("name") if by else None
            self.activity = (self.activity + [{**event, "who": who}])[-120:]
        return event

    def chat(self, member_id: str, text: str) -> None:
        text = " ".join(str(text).split())[:200]
        if not text:
            raise RoomError("say something first")
        self.log("chat", member_id, text=text)

    # ---------------------------------------------------------------- members

    def join(self, token: str, name: str, password: str = "") -> dict:
        for m in self.members.values():
            if m.get("token") == token:
                if m.get("kicked"):
                    raise RoomError("you were removed from this room")
                if name and name != m["name"]:
                    m["name"] = name[:24]
                return m
        if self.closed:
            raise RoomError("the host closed this room")
        if self.settings.password and password != self.settings.password:
            raise RoomError("wrong password")
        spectator = self.locked or self.phase != "lobby"
        can_play = (self.phase == "auction" and not self.locked and len(self.franchises) < self.settings.max_franchises
                    and self.auction.get("status") not in ("done", "closed"))
        if spectator and not self.settings.spectators and not can_play:
            raise RoomError("this room is closed to new people")
        member_id = f"m{len(self.members) + 1}"
        member = {"id": member_id, "token": token, "name": (name or "Guest")[:24], "franchise": None,
                  "spectator": spectator, "connected": False, "ready": False, "watchlist": [], "kicked": False}
        self.members[member_id] = member
        if self.host is None:
            self.host = member_id
        self.log("join", member_id, name=member["name"])
        return member

    def is_host(self, member_id: str) -> bool:
        return member_id == self.host

    def require_host(self, member_id: str):
        if not self.is_host(member_id):
            raise RoomError("only the host can do that")

    def franchise_of(self, member_id: str) -> Optional[dict]:
        fid = self.members.get(member_id, {}).get("franchise")
        return self.franchises.get(fid) if fid else None

    # ------------------------------------------------------------- franchises

    def _check_identity(self, data: dict, fid: Optional[str]) -> dict:
        if self.settings.pool == "mini2027" and data.get("ipl") not in IPL_NAMES:
            raise RoomError("in the 2027 mini auction, pick one of the ten IPL teams")
        name = str(data.get("name", "")).strip()[:32]
        short = str(data.get("short", "")).strip()[:4] or name[:3]
        if not name:
            raise RoomError("give the franchise a name")
        for other in self.franchises.values():
            if other["id"] != fid and other["name"].lower() == name.lower():
                raise RoomError("that name is taken")
        colours = [c for c in data.get("colours", []) if isinstance(c, str) and HEX.fullmatch(c)][:2]
        while len(colours) < 2:
            colours.append(COLOURS[len(colours)])
        emblem = data.get("emblem") if data.get("emblem") in EMBLEMS else "circle"
        crest = clean_crest(data.get("crest"))
        home = data.get("home")
        if home not in home_grounds(self.settings.pool):
            raise RoomError("choose a home ground from the list")
        if not self.settings.share_grounds:
            for other in self.franchises.values():
                if other["id"] != fid and other["home"] == home:
                    raise RoomError("another franchise has that home ground")
        ipl = data.get("ipl") if data.get("ipl") in IPL_NAMES else None
        if ipl:
            for other in self.franchises.values():
                if other["id"] != fid and other.get("ipl") == ipl:
                    raise RoomError("another franchise is playing as that IPL team")
        return {"name": name, "short": short, "colours": colours, "emblem": emblem, "home": home, "ipl": ipl, "crest": crest}

    def _new_franchise(self, identity: dict, owner: Optional[str], ai_level: Optional[str]) -> dict:
        fid = f"f{len(self.franchises) + 1}"
        while fid in self.franchises:
            fid = f"f{int(fid[1:]) + 1}"
        franchise = {"id": fid, **identity, "owner": owner, "ai": ai_level is not None,
                     "level": ai_level or self.settings.ai_level, "autopilot": False,
                     "purse": self.settings.purse, "players": [], "prices": {}, "lineup": None, "lineups": {},
                     "rtm_left": 0}
        self.franchises[fid] = franchise
        return franchise

    def set_franchise(self, member_id: str, data: dict) -> None:
        member = self.members[member_id]
        current = self.franchise_of(member_id)
        if self.phase == "auction" and not current:
            return self.join_auction(member_id, data)
        if self.phase != "lobby":
            raise RoomError("franchises are locked once bidding starts")
        if member["spectator"]:
            raise RoomError("spectators cannot run a franchise")
        identity = self._check_identity(data, current["id"] if current else None)
        if current:
            current.update(identity)
        else:
            if len(self.franchises) >= self.settings.max_franchises:
                raise RoomError("the room is full")
            current = self._new_franchise(identity, member_id, None)
            member["franchise"] = current["id"]
        self.log("franchise", member_id, franchise=current["id"], identity=identity)

    def open_places(self) -> int:
        """Places a newcomer could take with a side of their own right now."""
        if self.closed or self.locked or self.phase not in ("lobby", "auction"):
            return 0
        if self.phase == "auction" and self.auction.get("status") in ("done", "closed"):
            return 0
        return max(0, self.settings.max_franchises - len(self.franchises))

    def join_auction(self, member_id: str, data: dict) -> None:
        """Someone who arrives after the start brings a new side into the
        auction, if a place is free: it gets the full purse and bids on the
        players still to come."""
        if self.locked or self.closed:
            raise RoomError("the host has locked this room")
        if self.auction.get("status") in ("done", "closed"):
            raise RoomError("the auction has finished")
        if len(self.franchises) >= self.settings.max_franchises:
            raise RoomError("the room is full")
        member = self.members[member_id]
        identity = self._check_identity(data, None)
        franchise = self._new_franchise(identity, member_id, None)
        self._equip(franchise)
        member["franchise"] = franchise["id"]
        member["spectator"] = False
        self.fair = self._fair_prices()
        self.log("franchise", member_id, franchise=franchise["id"], identity=identity, late=True)

    def _equip(self, f: dict) -> None:
        """Purse, right-to-match cards and, in the official mode, the squad
        the team kept, for a side entering the auction."""
        f["purse"] = self.settings.purse
        f["rtm_left"] = self.settings.rtm_cards if (self.settings.auction_type == "mega" and f.get("ipl")) else 0
        if self.pool.get("official"):
            kept = self.pool["retained"].get(f["ipl"], [])
            f["players"] = [k["name"] for k in kept]
            f["prices"] = {k["name"]: k["price"] for k in kept}
            f["retained"] = [k["name"] for k in kept]
            f["purse"] = self.pool["purses"].get(f["ipl"], 0)
            f["rtm_left"] = 0

    def add_ai(self, member_id: str, level: Optional[str] = None) -> None:
        self.require_host(member_id)
        if self.phase not in ("lobby", "auction"):
            raise RoomError("AI franchises join before the season")
        if self.phase == "auction" and self.auction.get("status") in ("done", "closed"):
            raise RoomError("the auction has finished")
        if len(self.franchises) >= self.settings.max_franchises:
            raise RoomError("the room is full")
        taken_names = {f["name"] for f in self.franchises.values()} | {f.get("ipl") for f in self.franchises.values()}
        taken_homes = {f["home"] for f in self.franchises.values()}
        grounds = home_grounds(self.settings.pool)
        for name, short, colours, home in IPL_IDENTITIES:
            if name in taken_names:
                continue
            if home not in grounds or (home in taken_homes and not self.settings.share_grounds):
                home = next((g for g in grounds if g not in taken_homes), grounds[0])
            identity = {"name": name, "short": short, "colours": colours, "emblem": "shield", "home": home, "ipl": name}
            franchise = self._new_franchise(identity, None, level or self.settings.ai_level)
            if self.phase == "auction":
                self._equip(franchise)
                self.fair = self._fair_prices()
            self.log("add_ai", member_id, franchise=franchise["id"], name=name)
            return
        raise RoomError("no more AI identities")

    def close(self, member_id: str) -> None:
        """The host ends the room: bidding and matches stop, it leaves the
        public list and takes no one new. Results stay readable."""
        self.require_host(member_id)
        if self.closed:
            return
        self.closed = True
        self.locked = True
        self.settings.listed = False
        if self.phase == "auction":
            self.auction["status"] = "closed"
            self.auction["lot"] = None
        self.season["running"] = False
        self.log("room_closed", member_id)

    def fill_ai(self, member_id: str) -> None:
        """Give every empty place to an AI manager."""
        self.require_host(member_id)
        while len(self.franchises) < self.settings.max_franchises:
            try:
                self.add_ai(member_id)
            except RoomError:
                break

    def take_over(self, member_id: str, fid: str) -> None:
        """Run an AI franchise yourself, before or during the auction: someone
        who arrives late does not have to watch."""
        member = self.members[member_id]
        franchise = self.franchises.get(fid)
        if not franchise or not franchise["ai"] or franchise.get("owner"):
            raise RoomError("only an AI franchise can be taken over")
        if self.franchise_of(member_id):
            raise RoomError("you already run a franchise")
        if self.phase not in ("lobby", "auction"):
            raise RoomError("franchises are settled once the season starts")
        franchise.update({"owner": member_id, "ai": False, "autopilot": False})
        member["franchise"] = fid
        member["spectator"] = False
        self.log("takeover", member_id, franchise=fid, name=franchise["name"])

    def remove_franchise(self, member_id: str, fid: str) -> None:
        self.require_host(member_id)
        if self.phase != "lobby":
            raise RoomError("franchises are locked once bidding starts")
        franchise = self.franchises.pop(fid, None)
        if not franchise:
            raise RoomError("no such franchise")
        if franchise["owner"]:
            self.members[franchise["owner"]]["franchise"] = None
        self.log("remove_franchise", member_id, franchise=fid)

    def kick(self, member_id: str, target: str) -> None:
        self.require_host(member_id)
        if target == member_id or target not in self.members:
            raise RoomError("cannot remove that person")
        member = self.members[target]
        member["kicked"] = True
        if self.phase == "lobby" and member["franchise"]:
            self.franchises.pop(member["franchise"], None)
            member["franchise"] = None
        elif member["franchise"]:
            self.franchises[member["franchise"]]["autopilot"] = True
        self.log("kick", member_id, member=target)

    def transfer_host(self, member_id: str, target: str) -> None:
        self.require_host(member_id)
        if target not in self.members or self.members[target].get("kicked"):
            raise RoomError("no such person")
        self.host = target
        self.log("host", member_id, member=target)

    def set_autopilot(self, member_id: str, fid: str, on: bool) -> None:
        franchise = self.franchises.get(fid)
        if not franchise or franchise["ai"]:
            raise RoomError("no such franchise")
        if franchise["owner"] != member_id and not self.is_host(member_id):
            raise RoomError("only the owner or the host can do that")
        franchise["autopilot"] = bool(on)
        self.log("autopilot", member_id, franchise=fid, on=bool(on))

    def live_settings(self) -> set:
        """Rules the host may still change: everything in the lobby; once
        bidding starts, only what does not change the money or the squads."""
        if self.phase == "lobby":
            return set(asdict(self.settings))
        live = {"ai_level", "helpers", "spectators", "listed", "password", "lineup_window", "lineup_window_first", "match_mode"}
        if self.phase == "auction":
            live |= {"timer", "timer_bid", "timer_fast", "nominations"}
        if not self.season.get("generated"):
            live |= {"format", "playoffs", "impact_player"}
        return live

    def change_settings(self, member_id: str, changes: dict) -> list:
        self.require_host(member_id)
        frozen = [k for k in changes if k not in self.live_settings()]
        if frozen:
            raise RoomError(f"{', '.join(frozen)} cannot change once bidding has started")
        if self.phase != "lobby":
            problems = apply_settings(self.settings, changes)
            for f in self.franchises.values():
                if f["ai"] and "ai_level" in changes:
                    f["level"] = self.settings.ai_level
            self.log("settings", member_id, changes={k: (v if k != "password" else bool(v)) for k, v in changes.items()})
            return problems
        before = self.settings.pool
        problems = apply_settings(self.settings, changes)
        if self.settings.pool != before:
            grounds = home_grounds(self.settings.pool)
            for f in self.franchises.values():
                if f["home"] not in grounds:
                    f["home"] = grounds[0]
        for f in self.franchises.values():
            f["purse"] = self.settings.purse
            if f["ai"]:
                f["level"] = changes.get("ai_level", f["level"]) if "ai_level" in changes else f["level"]
        self.log("settings", member_id, changes={k: (v if k != "password" else bool(v)) for k, v in changes.items()})
        return problems

    # ---------------------------------------------------------------- auction

    def squad_state(self, f: dict) -> SquadState:
        players = self.pool["by_name"]
        return SquadState(purse=f["purse"], players=[(n, f["prices"][n], bool(players[n].get("overseas")))
                                                     for n in f["players"]])

    def auction_players(self) -> list:
        """Players who can be bought: in the official mode, the list only."""
        return [p for p in self.pool["players"] if "retained_by" not in p]

    def cheapest_left(self) -> int:
        sold = self.auction["sold"]
        prices = [p["base"] for p in self.auction_players() if p["name"] not in sold]
        return min(prices) if prices else 0

    def _fair_prices(self) -> dict:
        target = min(self.settings.squad_max, max(self.settings.squad_min, 22))
        purse = self.settings.purse
        if self.pool.get("official"):  # what the teams actually bring
            purses = [self.pool["purses"].get(f.get("ipl"), 0) for f in self.franchises.values()] or [0]
            purse = int(sum(purses) / len(purses))
            target = max(1, target - min(len(v) for v in self.pool["retained"].values()))
        return ai_mod.fair_prices(self.auction_players(), max(1, len(self.franchises)), purse, target)

    def build_official_sets(self) -> None:
        """The 2027 list in the IPL's order: set 1 of each role (capped
        batters, all-rounders, wicketkeepers, fast bowlers, spinners, then
        the same uncapped), then set 2, and so on; by list number within a
        set. Retained players are not auctioned."""
        order = {"BA": 0, "AL": 1, "WK": 2, "FA": 3, "SP": 4}

        def key(p):
            code = p["set_code"]
            uncapped = code.startswith("U")
            stem = code[1:] if uncapped else code
            letters = "".join(ch for ch in stem if ch.isalpha())
            number = int("".join(ch for ch in stem if ch.isdigit()) or 0)
            return (number, uncapped, order.get(letters, 9), p["list_no"])
        listed = sorted((p for p in self.pool["players"] if "list_no" in p), key=key)
        sets: list = []
        for p in listed:
            if not sets or sets[-1]["name"] != p["set"]:
                sets.append({"name": p["set"], "players": []})
            sets[-1]["players"].append(p["name"])
        self.auction["sets"] = [{"name": s["name"], "count": len(s["players"])} for s in sets]
        self.auction["queue"] = [{"name": n, "set": s["name"]} for s in sets for n in s["players"]]
        self.auction["reserve"] = []

    def build_sets(self) -> None:
        if self.pool.get("official"):
            return self.build_official_sets()
        # Every player in the pool comes up in the main round, set by set; a
        # host can cap the list with main_list. Marquee: the top base prices.
        players = sorted(self.pool["players"], key=lambda p: (p["base"], p["value"]), reverse=True)
        n = len(self.franchises)
        size = self.settings.main_list or len(players)
        main, reserve = players[:size], players[size:]
        marquee = [p["name"] for p in main[: max(8, 2 * n)]]
        sets = [{"name": "Marquee", "players": marquee}]
        rest = [p for p in main if p["name"] not in set(marquee)]
        for tier, low, high in SET_TIERS:
            for role, label in ROLE_SETS:
                names = [p["name"] for p in rest if p["role"] == role and low <= p["base"] <= high]
                if names:
                    sets.append({"name": f"{label} {tier}", "players": names})
        for s in sets:
            self.rng.shuffle(s["players"])
        self.auction["set_players"] = {s["name"]: list(s["players"]) for s in sets}
        self.auction["sets"] = [{"name": s["name"], "count": len(s["players"])} for s in sets]
        self.auction["queue"] = [{"name": name, "set": s["name"]} for s in sets for name in s["players"]]
        self.auction["reserve"] = [p["name"] for p in reserve]

    def start_auction(self, member_id: str) -> None:
        self.require_host(member_id)
        if self.phase != "lobby":
            raise RoomError("the auction has already started")
        if not self.franchises:
            raise RoomError("make your side before starting")
        official = self.pool.get("official")
        if official:
            if any(not f.get("ipl") for f in self.franchises.values()):
                raise RoomError("in the 2027 mini auction every side is one of the ten IPL teams")
        else:
            problem = pool_can_fill(self.settings, self.pool["players"], len(self.franchises))
            if problem:
                raise RoomError(problem)
        self.phase = "auction"
        for f in self.franchises.values():
            self._equip(f)
        self.fair = self._fair_prices()
        self.build_sets()
        self.auction["status"] = "running"
        self.auction["between_until"] = time.time() + 0.6
        self.log("auction_start", member_id, players=len(self.auction["queue"]), sets=self.auction["sets"])

    def _open_next_lot(self) -> None:
        a = self.auction
        sold = a["sold"]
        while a["queue"] and a["queue"][0]["name"] in sold:
            a["queue"].pop(0)
        if not a["queue"]:
            a["lot"] = None
            if a["round"] == "main" and a["unsold"] and not a["reserve"]:
                # every set is done: unsold players come round once more, quicker
                self.log("main_round_done")
                a["queue"] = [{"name": n, "set": "Unsold, second round"} for n in a["unsold"]]
                a.setdefault("set_players", {})["Unsold, second round"] = list(a["unsold"])
                a["sets"] = a["sets"] + [{"name": "Unsold, second round", "count": len(a["unsold"])}]
                a["unsold"] = []
                a["round"] = "accelerated"
                a["between_until"] = time.time() + 2.0
                self.log("accelerated_start", None, players=len(a["queue"]))
                return
            if a["round"] == "main" and a["reserve"]:
                a["status"] = "main_done"
                self.log("main_round_done")
            else:
                a["status"] = "done"
                self.log("accelerated_round_done")
            return
        item = a["queue"].pop(0)
        player = self.pool["by_name"][item["name"]]
        a["lot_number"] += 1
        timer = self.settings.timer_fast if a["round"] == "accelerated" else self.settings.timer
        a["lot"] = {"number": a["lot_number"], "name": player["name"], "set": item["set"], "base": player["base"],
                    "bid": None, "leader": None, "ends_at": time.time() + timer, "remaining": None, "bids": 0}
        self.log("lot", None, number=a["lot_number"], player=player["name"], set=item["set"], base=player["base"])

    def _sell(self, fid: str, price: int, rtm: bool = False) -> None:
        a = self.auction
        lot = a["lot"]
        f = self.franchises[fid]
        player = self.pool["by_name"][lot["name"]]
        f["purse"] -= price
        f["players"].append(lot["name"])
        f["prices"][lot["name"]] = price
        fee = player_fee(self.settings, price, player.get("overseas"))
        a["sold"][lot["name"]] = {"franchise": fid, "price": price, "fee": fee, "rtm": rtm}
        if lot["name"] in a["unsold"]:
            a["unsold"].remove(lot["name"])
        self.log("sold", None, player=lot["name"], franchise=fid, price=price, fee=fee, rtm=rtm, number=lot["number"])
        a["lot"] = None
        a["rtm"] = None
        a["between_until"] = time.time() + GAP

    def rtm_holder(self, player: dict, buyer: str, price: int) -> Optional[dict]:
        """The franchise that may use a right-to-match card on this sale."""
        if self.settings.auction_type != "mega" or not player.get("last_team"):
            return None
        for f in self.franchises.values():
            if f["id"] != buyer and f.get("ipl") == player["last_team"] and f.get("rtm_left", 0) > 0:
                if bid_problem(self.settings, self.squad_state(f), price, price, player.get("overseas"), self.cheapest_left()) is None:
                    return f
        return None

    def _hammer(self) -> None:
        a = self.auction
        lot = a["lot"]
        if lot["leader"]:
            player = self.pool["by_name"][lot["name"]]
            holder = self.rtm_holder(player, lot["leader"], lot["bid"])
            if holder:
                lot["ends_at"] = None
                a["rtm"] = {"player": lot["name"], "buyer": lot["leader"], "holder": holder["id"], "price": lot["bid"],
                            "stage": "offer", "ends_at": time.time() + RTM_WINDOW, "remaining": None}
                self.log("rtm_offer", None, player=lot["name"], buyer=lot["leader"], holder=holder["id"], price=lot["bid"])
                return
            self._sell(lot["leader"], lot["bid"])
            return
        else:
            if lot["name"] not in a["unsold"]:
                a["unsold"].append(lot["name"])
            self.log("unsold", None, player=lot["name"], number=lot["number"])
        a["lot"] = None
        a["between_until"] = time.time() + GAP

    def tick(self) -> bool:
        """Advance the clock; returns True if anything changed."""
        a = self.auction
        if self.phase != "auction":
            return False
        now = time.time()
        vote = a.get("skip_vote")
        if vote and now >= vote["ends_at"]:
            a["skip_vote"] = None
            self.log("skip_vote_failed", None, set=vote["set"], reason="time")
            return True
        if a["status"] != "running":
            return False
        if a["lot"] is None:
            if a["between_until"] and now >= a["between_until"]:
                a["between_until"] = None
                self._open_next_lot()
                return True
            return False
        rtm = a.get("rtm")
        if rtm:
            if rtm["ends_at"] and now >= rtm["ends_at"]:
                self._rtm_timeout()
                return True
            return False
        if a["lot"]["ends_at"] and now >= a["lot"]["ends_at"]:
            self._hammer()
            return True
        return False

    # right to match (IPL 2025 mega auction rule): the player's last IPL team
    # may match the winning bid; the winning bidder then gets one final raise,
    # which the team holding the card may match or let go.
    def _rtm_timeout(self) -> None:
        rtm = self.auction["rtm"]
        if rtm["stage"] == "raise":
            self._rtm_finish(rtm["holder"], rtm["price"])
        else:
            self.log("rtm_decline", None, player=rtm["player"], holder=rtm["holder"], timeout=True)
            self._sell(rtm["buyer"], rtm["price"])

    def _rtm_finish(self, fid: str, price: int) -> None:
        rtm = self.auction["rtm"]
        if fid == rtm["holder"]:
            self.franchises[fid]["rtm_left"] -= 1
            self._sell(fid, price, rtm=True)
        else:
            self._sell(fid, price)

    def rtm_action(self, member_id: Optional[str], fid: str, action: str, amount: Optional[int] = None) -> None:
        a = self.auction
        rtm = a.get("rtm")
        f = self.franchises.get(fid)
        if member_id is not None and (not f or f["owner"] != member_id):
            raise RoomError("only the franchise involved can decide")
        if not rtm or a["status"] != "running":
            raise RoomError("no right-to-match decision is open")
        player = self.pool["by_name"][rtm["player"]]
        if rtm["stage"] == "offer" and fid == rtm["holder"]:
            if action == "use":
                rtm.update(stage="raise", ends_at=time.time() + RTM_WINDOW)
                self.log("rtm_use", member_id, player=rtm["player"], holder=fid, price=rtm["price"])
            elif action == "decline":
                self.log("rtm_decline", member_id, player=rtm["player"], holder=fid)
                self._sell(rtm["buyer"], rtm["price"])
            else:
                raise RoomError("use the card or let it go")
        elif rtm["stage"] == "raise" and fid == rtm["buyer"]:
            if action == "pass":
                self._rtm_finish(rtm["holder"], rtm["price"])
            elif action == "raise":
                amount = int(amount or 0)
                step, ok = rtm["price"], False
                while step < amount:
                    step = next_bid(step, step)
                    ok = step == amount
                if not ok:
                    raise RoomError("the final raise must be a valid bid above the matched price")
                problem = bid_problem(self.settings, self.squad_state(f), amount, amount, player.get("overseas"), self.cheapest_left())
                if problem:
                    raise RoomError(problem)
                rtm.update(stage="match", price=amount, ends_at=time.time() + RTM_WINDOW)
                self.log("rtm_raise", member_id, player=rtm["player"], buyer=fid, price=amount)
            else:
                raise RoomError("raise or pass")
        elif rtm["stage"] == "match" and fid == rtm["holder"]:
            if action == "match":
                holder = self.franchises[rtm["holder"]]
                if bid_problem(self.settings, self.squad_state(holder), rtm["price"], rtm["price"], player.get("overseas"),
                               self.cheapest_left()):
                    raise RoomError("not enough purse to match")
                self._rtm_finish(rtm["holder"], rtm["price"])
            elif action == "decline":
                self.log("rtm_decline", member_id, player=rtm["player"], holder=fid)
                self._sell(rtm["buyer"], rtm["price"])
            else:
                raise RoomError("match or let it go")
        else:
            raise RoomError("it is not your decision")

    def bid(self, member_id: Optional[str], fid: str, amount: int, lot_number: int, client_id: str) -> None:
        if client_id and client_id in self.processed:
            return  # a retried bid is counted once
        a = self.auction
        franchise = self.franchises.get(fid)
        if member_id is not None:
            if not franchise or franchise["owner"] != member_id:
                raise RoomError("you can only bid for your own franchise")
        if self.phase != "auction" or a["status"] != "running":
            raise RoomError("bidding is not open")
        lot = a["lot"]
        if not lot or lot["number"] != lot_number:
            raise RoomError("that player is no longer up")
        if time.time() >= (lot["ends_at"] or 0):
            raise RoomError("the timer has run out")
        if lot["leader"] == fid:
            raise RoomError("you already have the highest bid")
        player = self.pool["by_name"][lot["name"]]
        expected = next_bid(lot["bid"], lot["base"])
        problem = bid_problem(self.settings, self.squad_state(franchise), int(amount), expected,
                              player.get("overseas"), self.cheapest_left())
        if problem:
            raise RoomError(problem)
        lot["bid"], lot["leader"], lot["bids"] = expected, fid, lot["bids"] + 1
        lot["ends_at"] = max(lot["ends_at"], time.time() + self.settings.timer_bid)
        if client_id:
            self.processed = (self.processed + [client_id])[-2000:]
        entry = {"number": lot["number"], "player": lot["name"], "franchise": fid, "amount": expected, "at": time.time()}
        a["history"] = (a["history"] + [entry])[-200:]
        self.log("bid", member_id, **entry)

    def pause(self, member_id: str) -> None:
        self.require_host(member_id)
        a = self.auction
        if a["status"] != "running":
            raise RoomError("the auction is not running")
        a["status"] = "paused"
        if a.get("rtm") and a["rtm"]["ends_at"]:
            a["rtm"]["remaining"] = max(1.0, a["rtm"]["ends_at"] - time.time())
            a["rtm"]["ends_at"] = None
        elif a["lot"] and a["lot"]["ends_at"]:
            a["lot"]["remaining"] = max(0.0, a["lot"]["ends_at"] - time.time())
            a["lot"]["ends_at"] = None
        self.log("pause", member_id)

    def resume(self, member_id: str) -> None:
        self.require_host(member_id)
        a = self.auction
        if a["status"] != "paused":
            raise RoomError("the auction is not paused")
        a["status"] = "running"
        if a.get("rtm"):
            a["rtm"]["ends_at"] = time.time() + max(3.0, a["rtm"]["remaining"] or RTM_WINDOW)
            a["rtm"]["remaining"] = None
        elif a["lot"]:
            a["lot"]["ends_at"] = time.time() + max(3.0, a["lot"]["remaining"] or 0)
            a["lot"]["remaining"] = None
        else:
            a["between_until"] = time.time() + 0.4
        self.log("resume", member_id)

    def skip(self, member_id: str) -> None:
        self.require_host(member_id)
        a = self.auction
        if self.phase != "auction" or not a["lot"]:
            raise RoomError("no player is up")
        if a["lot"]["leader"]:
            raise RoomError("there is already a bid; let the timer run out")
        name = a["lot"]["name"]
        if name not in a["unsold"]:
            a["unsold"].append(name)
        a["lot"] = None
        a["between_until"] = time.time() + 0.4 if a["status"] == "running" else None
        self.log("skip", member_id, player=name)

    def sets_view(self) -> list:
        """Every set and its players, with what happened to each, for the
        "All sets" list."""
        a = self.auction
        by = self.pool["by_name"]
        queued = {item["name"] for item in a["queue"]}
        lot = a["lot"]["name"] if a.get("lot") else None
        out = []
        for s in a.get("sets", []):
            rows = []
            for name in a.get("set_players", {}).get(s["name"], []):
                sale = a["sold"].get(name)
                if sale:
                    status = {"status": "sold", "franchise": sale["franchise"], "price": sale["price"]}
                elif name == lot:
                    status = {"status": "up"}
                elif name in queued:
                    status = {"status": "to come"}
                else:
                    status = {"status": "unsold"}
                p = by.get(name, {})
                rows.append({"name": name, "role": p.get("role"), "base": p.get("base"), "overseas": p.get("overseas"), **status})
            out.append({"name": s["name"], "players": rows})
        return out

    def current_set(self) -> Optional[str]:
        a = self.auction
        if a["round"] != "main":
            return None
        if a["lot"]:
            return a["lot"]["set"]
        return a["queue"][0]["set"] if a["queue"] else None

    def propose_skip_set(self, member_id: str) -> None:
        """The host asks to skip the rest of the current set. Everyone who runs
        a side votes; if all agree, its remaining players are skipped."""
        self.require_host(member_id)
        a = self.auction
        if self.phase != "auction" or a["status"] not in ("running", "paused"):
            raise RoomError("the auction is not on")
        name = self.current_set()
        if not name:
            raise RoomError("there is no set to skip")
        if a.get("skip_vote"):
            raise RoomError("a vote is already on")
        voters = {f["owner"] for f in self.franchises.values() if f.get("owner") and not f["ai"]} | {member_id}
        a["skip_vote"] = {"set": name, "by": member_id, "voters": sorted(voters), "yes": [member_id], "ends_at": time.time() + SKIP_VOTE_WINDOW}
        self.log("skip_vote", member_id, set=name)
        self._settle_skip_vote()

    def vote_skip_set(self, member_id: str, yes: bool) -> None:
        vote = self.auction.get("skip_vote")
        if not vote:
            raise RoomError("there is no vote on")
        if member_id not in vote["voters"]:
            raise RoomError("only people running a side vote")
        if not yes:
            self.auction["skip_vote"] = None
            self.log("skip_vote_failed", member_id, set=vote["set"], reason="no")
            return
        if member_id not in vote["yes"]:
            vote["yes"].append(member_id)
        self._settle_skip_vote()

    def cancel_skip_vote(self, member_id: str) -> None:
        self.require_host(member_id)
        vote = self.auction.get("skip_vote")
        if vote:
            self.auction["skip_vote"] = None
            self.log("skip_vote_failed", member_id, set=vote["set"], reason="cancelled")

    def _settle_skip_vote(self) -> None:
        a = self.auction
        vote = a.get("skip_vote")
        if not vote or set(vote["voters"]) - set(vote["yes"]):
            return
        a["skip_vote"] = None
        name = vote["set"]
        skipped = [item["name"] for item in a["queue"] if item["set"] == name]
        a["queue"] = [item for item in a["queue"] if item["set"] != name]
        lot = a["lot"]
        if lot and lot["set"] == name and not lot["leader"]:
            skipped.insert(0, lot["name"])
            a["lot"] = None
            a["between_until"] = time.time() + 0.4 if a["status"] == "running" else None
        for n in skipped:  # back for the accelerated round, like unsold players
            if n not in a["unsold"] and n not in a["sold"]:
                a["unsold"].append(n)
        self.log("skip_set", None, set=name, players=len(skipped))

    def nominate(self, member_id: str, names: list) -> None:
        f = self.franchise_of(member_id)
        if not f:
            raise RoomError("only franchises nominate")
        if self.auction["status"] not in {"main_done"}:
            raise RoomError("nominations open after the main round")
        allowed = set(self.auction["reserve"]) | set(self.auction["unsold"])
        picks = [n for n in dict.fromkeys(names) if n in allowed][: self.settings.nominations]
        self.auction["nominations"][f["id"]] = picks
        self.log("nominate", member_id, franchise=f["id"], players=picks)

    def accelerated(self, member_id: str) -> None:
        """Re-run unsold players and nominated reserve players on a short timer."""
        self.require_host(member_id)
        a = self.auction
        if a["status"] not in {"main_done", "done"}:
            raise RoomError("the main round is still on")
        for f in self.franchises.values():
            if (f["ai"] or f["autopilot"]) and f["id"] not in a["nominations"]:
                available = [self.pool["by_name"][n] for n in a["reserve"] if n not in a["sold"]]
                a["nominations"][f["id"]] = ai_mod.nominate(f, available, self.fair, self.settings.nominations)
        names = list(a["unsold"])
        for picks in a["nominations"].values():
            names += [n for n in picks if n not in names and n not in a["sold"]]
        if not names:
            raise RoomError("nobody left to auction")
        a["queue"] = [{"name": n, "set": "Accelerated"} for n in names]
        a["unsold"] = []
        a["nominations"] = {}
        a["round"] = "accelerated"
        a["status"] = "running"
        a["between_until"] = time.time() + 0.6
        self.log("accelerated_start", member_id, players=len(names))

    def squads_legal(self) -> Optional[str]:
        for f in self.franchises.values():
            state = self.squad_state(f)
            if state.size < self.settings.squad_min:
                return f"{f['name']} has {state.size} players; the smallest squad is {self.settings.squad_min}"
            if state.overseas > self.settings.overseas_max:
                return f"{f['name']} has too many overseas players"
            if state.size - state.overseas < domestic_needed(self.settings):
                return f"{f['name']} needs {domestic_needed(self.settings)} domestic players to field an XI"
        return None

    def fill_squads(self, member_id: str) -> None:
        """Short squads take the best-value players left at base price."""
        self.require_host(member_id)
        a = self.auction
        if a["status"] not in {"main_done", "done"}:
            raise RoomError("fill squads after the bidding")
        left = sorted((p for p in self.auction_players() if p["name"] not in a["sold"]),
                      key=lambda p: p["value"], reverse=True)
        for f in sorted(self.franchises.values(), key=lambda f: len(f["players"])):
            while True:
                state = self.squad_state(f)
                short_domestic = domestic_needed(self.settings) - (state.size - state.overseas)
                if state.size >= self.settings.squad_min and short_domestic <= 0:
                    break
                if state.size >= self.settings.squad_max:
                    raise RoomError(f"{f['name']} cannot complete its squad")
                must_be_domestic = short_domestic >= max(1, self.settings.squad_min - state.size) or \
                    short_domestic >= self.settings.squad_max - state.size
                budget = max_bid(self.settings, state, self.cheapest_left())
                pick = next((p for p in left if p["base"] <= budget
                             and not (p.get("overseas") and (must_be_domestic or state.overseas >= self.settings.overseas_max))), None)
                if not pick:
                    raise RoomError(f"{f['name']} cannot complete its squad")
                left.remove(pick)
                f["purse"] -= pick["base"]
                f["players"].append(pick["name"])
                f["prices"][pick["name"]] = pick["base"]
                a["sold"][pick["name"]] = {"franchise": f["id"], "price": pick["base"]}
                if pick["name"] in a["unsold"]:
                    a["unsold"].remove(pick["name"])
                self.log("fill", member_id, player=pick["name"], franchise=f["id"], price=pick["base"])

    def end_auction(self, member_id: str) -> None:
        self.require_host(member_id)
        if self.phase != "auction":
            raise RoomError("the auction is not on")
        if self.auction["lot"]:
            raise RoomError("wait for the current player to be sold")
        if len(self.franchises) < 2:
            raise RoomError("a season needs at least two sides: share the code so someone can join, or add an AI side")
        problem = self.squads_legal()
        if problem:
            raise RoomError(problem)
        self.auction["status"] = "closed"
        self.phase = "season"
        for f in self.franchises.values():
            f["lineup"] = self.auto(f)
        self.log("auction_end", member_id)

    # ------------------------------------------------------------- AI bidding

    def ai_bidders(self) -> list:
        return [f for f in self.franchises.values() if f["ai"] or f["autopilot"]]

    def ai_ceiling(self, f: dict, player: dict) -> int:
        a = self.auction
        squad = {"players": f["players"], "purse": f["purse"],
                 "roles": {n: self.pool["by_name"][n]["role"] for n in f["players"]},
                 "overseas": sum(1 for n in f["players"] if self.pool["by_name"][n].get("overseas"))}
        remaining = [self.pool["by_name"][i["name"]] for i in a["queue"][:150]]
        rng = random.Random(seed_for(self.code, f"{f['id']}:{a['lot_number']}"))
        return ai_mod.ceiling(f, player, fair=self.fair, settings=self.settings, squad=squad, remaining=remaining,
                              cheapest=self.cheapest_left(), rng=rng)

    def ai_rtm(self, f: dict) -> Optional[tuple]:
        """An AI franchise's right-to-match decision, if one is waiting on it."""
        rtm = self.auction.get("rtm")
        if not rtm or self.auction["status"] != "running":
            return None
        player = self.pool["by_name"][rtm["player"]]
        top = self.ai_ceiling(f, player)
        # Keeping a former player is worth a little more to the team holding the
        # card than buying a new one would be.
        keep = int(top * 1.15)
        if rtm["stage"] == "offer" and f["id"] == rtm["holder"]:
            return ("use", None) if rtm["price"] <= keep else ("decline", None)
        if rtm["stage"] == "match" and f["id"] == rtm["holder"]:
            ok = rtm["price"] <= keep and not bid_problem(self.settings, self.squad_state(f), rtm["price"], rtm["price"],
                                                          player.get("overseas"), self.cheapest_left())
            return ("match", None) if ok else ("decline", None)
        if rtm["stage"] == "raise" and f["id"] == rtm["buyer"]:
            ceiling = min(top, max_bid(self.settings, self.squad_state(f), self.cheapest_left()))
            amount, step = None, rtm["price"]
            while True:
                step = next_bid(step, step)
                if step > ceiling:
                    break
                amount = step
            return ("raise", amount) if amount else ("pass", None)
        return None

    def ai_wants(self, f: dict) -> Optional[tuple]:
        a = self.auction
        lot = a["lot"]
        if self.phase != "auction" or a["status"] != "running" or not lot or lot["leader"] == f["id"]:
            return None
        if a.get("rtm") or not lot["ends_at"]:
            return None
        player = self.pool["by_name"][lot["name"]]
        amount = next_bid(lot["bid"], lot["base"])
        top = self.ai_ceiling(f, player)
        if amount > top:
            return None
        if bid_problem(self.settings, self.squad_state(f), amount, amount, player.get("overseas"), self.cheapest_left()):
            return None
        return lot["number"], amount

    # ------------------------------------------------------------- squads

    def players_of(self, f: dict) -> dict:
        return {n: self.pool["by_name"][n] for n in f["players"]}

    def auto(self, f: dict) -> Optional[dict]:
        return auto_lineup(f["players"], self.pool["by_name"], self.settings.pool, self.settings)

    def set_lineup(self, member_id: str, lineup: dict, match_id: Optional[str] = None) -> None:
        f = self.franchise_of(member_id)
        if not f:
            raise RoomError("only franchises pick lineups")
        if self.phase not in {"season"}:
            raise RoomError("lineups open after the auction")
        if lineup.get("auto"):
            lineup = self.auto(f)
        clean = {"xi": list(lineup.get("xi") or []), "bowlers": list(lineup.get("bowlers") or []),
                 "captain": lineup.get("captain"), "impact": lineup.get("impact") or None,
                 "toss": lineup.get("toss") or toss_default()}
        problem = lineup_problem(clean, f["players"], self.pool["by_name"], self.settings)
        if problem:
            raise RoomError(problem)
        if match_id:
            fixture = self.fixture(match_id)
            if fixture["status"] not in {"scheduled", "lineups"}:
                raise RoomError("lineups for that match are locked")
            f["lineups"][match_id] = clean
            window = self.season.get("window")
            if window and window["match"] == match_id and f["id"] not in window["submitted"]:
                window["submitted"].append(f["id"])
            f["lineup"] = clean  # carried into the next match unless changed
        else:
            f["lineup"] = clean
        self.log("lineup", member_id, franchise=f["id"], match=match_id)

    def open_window(self, m: dict) -> None:
        """Lineup window before a match: each side submits unseen; AI and
        autopilot sides submit at once."""
        m["status"] = "lineups"
        auto = [fid for fid in (m["home"], m["away"]) if self.franchises[fid]["ai"] or self.franchises[fid]["autopilot"]]
        for fid in auto:
            self.franchises[fid]["lineups"][m["id"]] = self.lineup_for(self.franchises[fid], m["id"])
        first = not any(x["status"] == "done" for x in self.season["fixtures"])
        seconds = self.settings.lineup_window_first if first else self.settings.lineup_window
        self.season["window"] = {"match": m["id"], "deadline": time.time() + seconds,
                                 "submitted": auto, "sides": [m["home"], m["away"]]}
        self.log("lineup_window", None, match=m["id"], seconds=seconds)

    def window_done(self) -> bool:
        window = self.season.get("window")
        if not window:
            return True
        return time.time() >= window["deadline"] or all(s in window["submitted"] for s in window["sides"])

    def extend_window(self, member_id: str, seconds: int) -> None:
        self.require_host(member_id)
        window = self.season.get("window")
        if not window:
            raise RoomError("no lineup window is open")
        seconds = int(seconds)
        if not -600 <= seconds <= 600:
            raise RoomError("change the window by at most ten minutes")
        window["deadline"] = max(time.time() + 3, window["deadline"] + seconds)
        self.log("window_change", member_id, match=window["match"], seconds=seconds)

    def close_window(self, member_id: str) -> None:
        self.require_host(member_id)
        window = self.season.get("window")
        if not window:
            raise RoomError("no lineup window is open")
        window["deadline"] = time.time()
        self.log("window_close", member_id, match=window["match"])

    def lineup_for(self, f: dict, match_id: str) -> dict:
        return f["lineups"].get(match_id) or f["lineup"] or self.auto(f)

    # ------------------------------------------------------------- season

    def homes(self) -> dict:
        return {fid: f["home"] for fid, f in self.franchises.items()}

    def generate_fixtures(self, member_id: str) -> None:
        self.require_host(member_id)
        if self.phase != "season":
            raise RoomError("fixtures come after the auction")
        if self.season["generated"]:
            raise RoomError("the fixtures are already out")
        teams = sorted(self.franchises)
        problem = season_mod.fixture_problem(teams, self.settings.format, self.homes())
        if problem:
            raise RoomError(problem)
        self.season["fixtures"] = season_mod.fixtures(teams, self.settings.format, self.homes())
        self.season["generated"] = True
        self.season["table"] = season_mod.standings(teams, self.season["fixtures"])
        self.log("fixtures", member_id, count=len(self.season["fixtures"]))

    def fixture(self, match_id: str) -> dict:
        for m in self.season["fixtures"]:
            if m["id"] == match_id:
                return m
        raise RoomError("no such match")

    def next_fixture(self) -> Optional[dict]:
        return next((m for m in self.season["fixtures"] if m["status"] == "scheduled"), None)

    def prepare_match(self, m: dict) -> dict:
        """Everything a simulation needs, fixed at the start of the match."""
        home, away = self.franchises[m["home"]], self.franchises[m["away"]]
        rng = random.Random(seed_for(self.code, f"toss:{m['id']}"))
        toss_winner = home["id"] if rng.random() < 0.5 else away["id"]
        lineups = {fid: self._trim_bowlers(self.lineup_for(self.franchises[fid], m["id"])) for fid in (home["id"], away["id"])}
        decision = lineups[toss_winner].get("toss") or toss_default()
        return {"match": m["id"], "home": home["id"], "away": away["id"], "venue": m["venue"],
                "seed": seed_for(self.code, f"match:{m['id']}") % 2_000_000_000, "toss_winner": toss_winner,
                "decision": decision, "lineups": lineups, "impact": self.settings.impact_player,
                "pool": self.settings.pool}

    def _trim_bowlers(self, lineup: dict) -> dict:
        """Lineups saved before the bowler cap may list every all-rounder;
        keep the best seven bowlers so overs go to real bowlers."""
        from auction.lineup import MAX_BOWLERS
        bowlers = list(lineup.get("bowlers") or [])
        if len(bowlers) <= MAX_BOWLERS:
            return lineup
        by = self.pool["by_name"]
        quality = lambda n: (by.get(n, {}).get("records") or {}).get("bowl") or {}
        ranked = sorted(bowlers, key=lambda n: -(quality(n).get("balls", 0)))
        return {**lineup, "bowlers": ranked[:MAX_BOWLERS]}

    @staticmethod
    def simulate(spec: dict, overrides: Optional[dict] = None) -> dict:
        home = team_plan(spec["home"], spec["lineups"][spec["home"]])
        away = team_plan(spec["away"], spec["lineups"][spec["away"]])
        result = play(home, away, pool=spec["pool"], venue=spec["venue"], seed=spec["seed"],
                      toss_winner=spec["toss_winner"], decision=spec["decision"], impact_rule=spec["impact"],
                      overrides=overrides)
        result["toss"] = {"winner": spec["toss_winner"], "decision": spec["decision"]}
        result["venue"] = spec["venue"]
        result["seed"] = spec["seed"]
        result["impact"] = match_impact(result, wicket_cost(spec["pool"]))
        if result["impact"]:
            result["player_of_match"] = max(result["impact"], key=result["impact"].get)
        result["lineups"] = spec["lineups"]
        result["win_curve"] = win_curve(result, spec["pool"])
        return result

    def finish_match(self, m: dict, result: dict) -> None:
        m["status"] = "done"
        m["result"] = {k: result[k] for k in ("winner", "margin", "toss", "player_of_match", "impact")}
        m["result"]["innings"] = [{k: inn[k] for k in ("team", "opponent", "runs", "wickets", "overs")} |
                                  {"batting": inn["batting"], "bowling": inn["bowling"]} for inn in result["innings"]]
        m["summary"] = " · ".join(f"{self.franchises[inn['team']]['short']} {inn['runs']}/{inn['wickets']} ({inn['overs']})"
                                  for inn in result["innings"])
        self.matches[m["id"]] = result
        self.match_cache[m["id"]] = result
        teams = sorted(self.franchises)
        self.season["table"] = season_mod.standings(teams, self.season["fixtures"])
        self.season["fixtures"] += season_mod.next_playoffs(self.settings.playoffs, self.season["table"],
                                                           self.season["fixtures"], self.homes())
        winner = result["winner"]
        self.log("result", None, match=m["id"], winner=winner, margin=result["margin"], summary=m["summary"])
        if self.next_fixture() is None:
            self.close_season()

    def close_season(self) -> None:
        fixtures = self.season["fixtures"]
        owner = {n: fid for fid, f in self.franchises.items() for n in f["players"]}
        prices = {n: f["prices"][n] for f in self.franchises.values() for n in f["players"]}
        ages = {n: p.get("age") for n, p in self.pool["by_name"].items() if p.get("age") is not None}
        stats = season_mod.player_stats(fixtures, owner)
        self.season["stats"] = stats
        self.season["awards"] = season_mod.awards(stats, ages, prices)
        league_only = self.settings.playoffs == "none"
        self.season["champion"] = (self.season["table"][0]["team"] if league_only and self.season["table"]
                                   else season_mod.champion(fixtures))
        self.season["running"] = False
        self.phase = "done"
        self.log("season_end", None, champion=self.season["champion"])

    # ------------------------------------------------------------- views

    def view(self, member_id: Optional[str]) -> dict:
        a = self.auction
        lot = None
        if a["lot"]:
            lot = {k: a["lot"][k] for k in ("number", "name", "set", "base", "bid", "leader", "bids")}
            lot["ends_in"] = round(max(0.0, a["lot"]["ends_at"] - time.time()), 2) if a["lot"]["ends_at"] else None
            lot["remaining"] = a["lot"]["remaining"]
            lot["next_bid"] = next_bid(a["lot"]["bid"], a["lot"]["base"])
        member = self.members.get(member_id) if member_id else None
        own = self.franchise_of(member_id) if member_id else None
        cheapest = self.cheapest_left() if self.phase == "auction" else 0
        franchises = []
        for f in self.franchises.values():
            state = self.squad_state(f)
            franchises.append({
                "id": f["id"], "name": f["name"], "short": f["short"], "colours": f["colours"], "emblem": f["emblem"],
                "crest": f.get("crest"),
                "home": f["home"], "owner": f["owner"], "ai": f["ai"], "level": f["level"] if f["ai"] else None,
                "autopilot": f["autopilot"], "purse": f["purse"], "size": state.size, "overseas": state.overseas,
                "ipl": f.get("ipl"), "rtm_left": f.get("rtm_left", 0),
                "players": [{"name": n, "price": f["prices"][n], "retained": n in f.get("retained", [])} for n in f["players"]],
                "max_bid": max_bid(self.settings, state, cheapest) if self.phase == "auction" else None,
                "connected": bool(f["owner"] and self.members.get(f["owner"], {}).get("connected")),
            })
        season = {k: self.season[k] for k in ("table", "champion", "awards", "generated", "running")}
        season["await_next"] = bool(self.season.get("await_next"))
        window = self.season.get("window")
        season["window"] = ({"match": window["match"], "ends_in": round(max(0.0, window["deadline"] - time.time()), 1),
                             "submitted": window["submitted"], "sides": window["sides"]} if window else None)
        season["fixtures"] = [{k: v for k, v in m.items() if k != "result"} | (
            {"winner": m["result"]["winner"], "margin": m["result"]["margin"],
             "player_of_match": m["result"].get("player_of_match")} if m.get("result") else {})
            for m in self.season["fixtures"]]
        season["live"] = self.season.get("live")
        season["managed"] = self.season.get("managed")
        season["leaders"] = self._leaders()
        upcoming = [i["name"] for i in a["queue"][:15]]
        return {
            "seq": self.seq,
            "room": {"code": self.code, "name": self.name, "phase": self.phase, "host": self.host,
                     "locked": self.locked, "closed": self.closed, "settings": self.settings.public(), "pool_label": POOL_LABELS[self.settings.pool],
                     "places": self.open_places()},
            "you": {"id": member_id, "name": member["name"] if member else None,
                    "franchise": member["franchise"] if member else None, "host": self.is_host(member_id) if member_id else False,
                    "spectator": member["spectator"] if member else True,
                    "watchlist": member["watchlist"] if member else []},
            "members": [{"id": m["id"], "name": m["name"], "franchise": m["franchise"], "connected": m["connected"],
                         "ready": m["ready"], "spectator": m["spectator"]} for m in self.members.values() if not m.get("kicked")],
            "franchises": franchises,
            "auction": {"status": a["status"], "round": a["round"], "lot": lot, "sets": a["sets"],
                        "history": a["history"][-40:], "sold": a["sold"], "unsold": a["unsold"], "upcoming": upcoming,
                        "queue_left": len(a["queue"]), "reserve": a["reserve"] if a["status"] == "main_done" else [],
                        "nominations": {own["id"]: a["nominations"].get(own["id"], [])} if own else {},
                        "between": bool(a["between_until"]),
                        "current_set": self.current_set(),
                        "skip_vote": ({"set": a["skip_vote"]["set"], "voters": len(a["skip_vote"]["voters"]), "yes": len(a["skip_vote"]["yes"]),
                                       "can_vote": member_id in a["skip_vote"]["voters"], "voted": member_id in a["skip_vote"]["yes"],
                                       "left": sum(1 for i in a["queue"] if i["set"] == a["skip_vote"]["set"]) + (1 if a["lot"] and a["lot"]["set"] == a["skip_vote"]["set"] else 0),
                                       "ends_in": round(max(0.0, a["skip_vote"]["ends_at"] - time.time()), 1)}
                                      if a.get("skip_vote") else None),
                        "live_settings": sorted(self.live_settings()),
                        "rtm": ({**a["rtm"], "ends_in": round(max(0.0, a["rtm"]["ends_at"] - time.time()), 1) if a["rtm"]["ends_at"] else None}
                                if a.get("rtm") else None)},
            "activity": self.activity[-60:],
            "season": season,
            "lineup": {"default": own["lineup"], "matches": own["lineups"]} if own else None,
            "grounds": home_grounds(self.settings.pool),
            "identities": [{"name": n, "short": sh, "colours": c, "home": h if h in home_grounds(self.settings.pool) else None}
                           for n, sh, c, h in IPL_IDENTITIES],
            "now": time.time(),
        }

    def _leaders(self) -> dict:
        fixtures = [m for m in self.season["fixtures"] if m["status"] == "done"]
        if not fixtures:
            return {}
        owner = {n: fid for fid, f in self.franchises.items() for n in f["players"]}
        stats = season_mod.player_stats(fixtures, owner)
        rows = list(stats.values())
        top = lambda key, n=5: [{"player": r["player"], "team": r["team"], key: r[key]}
                                for r in sorted(rows, key=lambda r: r[key] or 0, reverse=True)[:n] if r[key]]
        return {"runs": top("runs"), "wickets": top("wickets"), "sixes": top("sixes"), "impact": top("impact")}
