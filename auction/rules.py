"""Auction rules: settings, bid increments and the checks every bid passes.

Money is integer lakh throughout (100 lakh = 1 crore).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

# IPL increments: 5 lakh to 1 crore, 10 lakh to 2 crore, 20 lakh to 5 crore,
# 25 lakh above.
INCREMENTS = [(100, 5), (200, 10), (500, 20), (10**9, 25)]


@dataclass
class Settings:
    pool: str = "next"                 # "next" or "legends"
    auction_type: str = "mega"         # mega: right-to-match cards; mini: overseas fee cap
    purse: int = 12_000                # lakh (120 crore)
    squad_min: int = 18
    squad_max: int = 25
    overseas_max: int = 8              # in the squad
    overseas_xi: int = 4               # in an XI (with the Impact Player)
    timer: int = 10                    # seconds for a new player
    timer_bid: int = 10                # seconds after a bid
    timer_fast: int = 8                # accelerated round
    max_franchises: int = 10
    spectators: bool = True
    share_grounds: bool = False
    show_value: bool = False  # kept for stored rooms; the model's player value is never shown
    helpers: bool = True
    password: str = ""
    ai_level: str = "standard"         # casual, standard, sharp
    format: str = "single"             # single, double
    playoffs: str = "four"             # four, two, none
    match_mode: str = "live"           # instant, live, managed
    impact_player: bool = True
    main_list: int = 0                 # players in the main list; 0 = automatic
    nominations: int = 5               # accelerated-round picks per franchise
    lineup_window: int = 180           # seconds to submit lineups before each match after the first
    lineup_window_first: int = 300     # seconds before the first match, when sides are picked from scratch
    rtm_cards: int = 6                 # right-to-match cards per IPL franchise (mega auction)
    listed: bool = False               # listed on the auction home page for anyone to join

    def public(self) -> dict:
        data = asdict(self)
        data["password"] = bool(self.password)
        return data


LIMITS = {
    "purse": (1_000, 50_000),
    "squad_min": (12, 25),
    "squad_max": (12, 30),
    "overseas_max": (0, 12),
    "overseas_xi": (0, 6),
    "timer": (5, 60),
    "timer_bid": (3, 60),
    "timer_fast": (3, 30),
    "max_franchises": (2, 10),
    "main_list": (0, 1000),
    "nominations": (0, 20),
    "lineup_window": (10, 900),
    "lineup_window_first": (10, 1800),
    "rtm_cards": (0, 6),
}
CHOICES = {
    "pool": {"next", "legends", "mini2027"},
    "auction_type": {"mega", "mini"},
    "ai_level": {"casual", "standard", "sharp"},
    "format": {"single", "double"},
    "playoffs": {"four", "two", "none"},
    "match_mode": {"instant", "live", "managed"},
}


def apply_settings(settings: Settings, changes: dict) -> list[str]:
    """Validate and apply host changes; returns the problems found."""
    problems = []
    for key, value in changes.items():
        if not hasattr(settings, key):
            problems.append(f"unknown setting {key}")
            continue
        current = getattr(settings, key)
        if isinstance(current, bool):
            setattr(settings, key, bool(value))
        elif isinstance(current, int):
            try:
                number = int(value)
            except (TypeError, ValueError):
                problems.append(f"{key} must be a whole number")
                continue
            low, high = LIMITS.get(key, (-(10**9), 10**9))
            if not low <= number <= high:
                problems.append(f"{key} must be between {low} and {high}")
                continue
            setattr(settings, key, number)
        else:
            text = str(value)
            if key in CHOICES and text not in CHOICES[key]:
                problems.append(f"{key} must be one of {sorted(CHOICES[key])}")
                continue
            setattr(settings, key, text[:64])
    if settings.pool == "mini2027":  # the real mini auction's rules
        settings.auction_type = "mini"
    if settings.squad_min > settings.squad_max:
        problems.append("the smallest squad is larger than the largest")
        settings.squad_min = settings.squad_max
    if settings.squad_min < 12:
        settings.squad_min = 12
    return problems


# IPL mini-auction rule: an overseas player is paid at most the lower of the
# top retention slab (18 crore) and the top price at the previous mega auction
# (27 crore). The franchise's purse is charged the full bid; the excess goes
# to the BCCI's player welfare fund. Mega auctions have no cap.
OVERSEAS_FEE_CAP = 1800


def player_fee(settings: Settings, price: int, overseas: Optional[bool]) -> int:
    if settings.auction_type == "mini" and overseas:
        return min(price, OVERSEAS_FEE_CAP)
    return price


def increment(price: int) -> int:
    for ceiling, step in INCREMENTS:
        if price < ceiling:
            return step
    return INCREMENTS[-1][1]


def next_bid(current: Optional[int], base: int) -> int:
    """The only valid next bid: the base price first, then one increment."""
    if current is None:
        return base
    return current + increment(current)


@dataclass
class SquadState:
    purse: int
    players: list = field(default_factory=list)   # [(name, price, overseas)]

    @property
    def size(self) -> int:
        return len(self.players)

    @property
    def overseas(self) -> int:
        return sum(1 for _, _, o in self.players if o)


def reserve(settings: Settings, squad_size_after: int, cheapest: int) -> int:
    """Money that must stay in the purse to reach the minimum squad at the
    cheapest base price still in the pool."""
    return max(0, settings.squad_min - squad_size_after) * cheapest


def max_bid(settings: Settings, squad: SquadState, cheapest: int) -> int:
    """The most this franchise may bid for the next player."""
    if squad.size >= settings.squad_max:
        return 0
    return max(0, squad.purse - reserve(settings, squad.size + 1, cheapest))


def domestic_needed(settings: Settings) -> int:
    """Domestic players a squad needs to field a legal XI."""
    return max(0, 11 - settings.overseas_xi)


def bid_problem(settings: Settings, squad: SquadState, amount: int, expected: int,
                overseas: Optional[bool], cheapest: int) -> Optional[str]:
    """Why a bid is not allowed, or None if it is."""
    if amount != expected:
        return "the bid has moved on"
    if squad.size >= settings.squad_max:
        return "your squad is full"
    if overseas and squad.overseas >= settings.overseas_max:
        return "no overseas places left"
    if overseas:
        domestic = squad.size - squad.overseas
        if squad.size + 1 + max(0, domestic_needed(settings) - domestic) > settings.squad_max:
            return "keep places for the domestic players an XI needs"
    if amount > max_bid(settings, squad, cheapest):
        return "not enough purse left to complete a squad"
    return None


def pool_can_fill(settings: Settings, players: list[dict], franchises: int) -> Optional[str]:
    """Check before the auction that every squad can be filled legally."""
    need = settings.squad_min * franchises
    if len(players) < need:
        return f"the pool has {len(players)} players; {franchises} squads of {settings.squad_min} need {need}"
    domestic = sum(1 for p in players if p.get("overseas") is False)
    unknown = sum(1 for p in players if p.get("overseas") is None)
    if domestic + unknown < max(settings.squad_min - settings.overseas_max, domestic_needed(settings)) * franchises:
        return "too few domestic players to fill every squad within the overseas limit"
    cheapest = sorted(p["base"] for p in players)[:need]
    if sum(cheapest) > settings.purse * franchises:
        return "the purse cannot cover the minimum squads at base prices"
    if settings.squad_min * min(p["base"] for p in players) > settings.purse:
        return "the purse cannot cover one minimum squad at base prices"
    return None
