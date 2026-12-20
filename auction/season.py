"""Season: fixtures, standings, playoffs, records and awards.

Points: 2 for a win, 1 each for a no result (a tie that three super overs
could not settle). Net run rate breaks ties on points. A side bowled out is
charged its full 20 overs, as in the IPL.
"""
from __future__ import annotations

from typing import Optional

OVERS = 20


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

def round_robin(teams: list[str]) -> list[list[tuple[str, str]]]:
    """Circle method: every pair once, one match per team per round.
    Home and away alternate so each side has as even a split as possible."""
    if len(teams) < 2:
        return []
    order = list(teams)
    if len(order) % 2:
        order.append(None)
    n = len(order)
    rounds = []
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = order[i], order[n - 1 - i]
            if a is None or b is None:
                continue
            # The fixed team alternates by round; the others by slot and round.
            if i == 0:
                home, away = (a, b) if r % 2 == 0 else (b, a)
            else:
                home, away = (a, b) if (i + r) % 2 == 0 else (b, a)
            pairs.append((home, away))
        rounds.append(pairs)
        order = [order[0]] + [order[-1]] + order[1:-1]
    return rounds


def fixtures(teams: list[str], fmt: str, homes: dict) -> list[dict]:
    rounds = round_robin(teams)
    # Home and away from a fixed rule, so every side's split is as even as it
    # can be: with an odd number of sides, i hosts j when (j - i) mod n is in
    # the first half; with an even number, the last side hosts the first half.
    index = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    odd = n if n % 2 else n - 1

    def host(a: str, b: str) -> bool:
        i, j = index[a], index[b]
        if n % 2 == 0 and (i == n - 1 or j == n - 1):
            other = j if i == n - 1 else i
            return (other < odd // 2 + odd % 2) == (i == n - 1)
        return 1 <= (j - i) % odd <= odd // 2

    rounds = [[(a, b) if host(a, b) else (b, a) for a, b in pairs] for pairs in rounds]
    if fmt == "double":
        rounds = rounds + [[(away, home) for home, away in pairs] for pairs in rounds]
    out = []
    for r, pairs in enumerate(rounds, start=1):
        for home, away in pairs:
            out.append({
                "id": f"L{len(out) + 1}",
                "stage": "league",
                "round": r,
                "home": home,
                "away": away,
                "venue": homes.get(home) or homes.get(away) or "Unknown",
                "status": "scheduled",
            })
    return out


def fixture_problem(teams: list[str], fmt: str, homes: dict) -> Optional[str]:
    if len(teams) < 2:
        return "a season needs at least two franchises"
    missing = [t for t in teams if not homes.get(t)]
    if missing:
        return "every franchise needs a home ground"
    return None


# ---------------------------------------------------------------------------
# standings
# ---------------------------------------------------------------------------

def _balls(overs_text: str) -> int:
    whole, _, part = str(overs_text).partition(".")
    return int(whole) * 6 + int(part or 0)


def standings(teams: list[str], matches: list[dict]) -> list[dict]:
    table = {t: {"team": t, "played": 0, "won": 0, "lost": 0, "no_result": 0, "points": 0,
                 "runs_for": 0, "balls_for": 0, "runs_against": 0, "balls_against": 0, "form": []}
             for t in teams}
    for m in matches:
        if m.get("stage") != "league" or m.get("status") != "done":
            continue
        result = m["result"]
        winner = result["winner"]
        for t in (m["home"], m["away"]):
            row = table[t]
            row["played"] += 1
            if winner == t:
                row["won"] += 1
                row["points"] += 2
                row["form"].append("W")
            elif winner == "Tie":
                row["no_result"] += 1
                row["points"] += 1
                row["form"].append("N")
            else:
                row["lost"] += 1
                row["form"].append("L")
        for inn in result["innings"]:
            balls = OVERS * 6 if inn["wickets"] >= 10 else _balls(inn["overs"])
            bat, bowl = inn["team"], inn["opponent"]
            table[bat]["runs_for"] += inn["runs"]
            table[bat]["balls_for"] += balls
            table[bowl]["runs_against"] += inn["runs"]
            table[bowl]["balls_against"] += balls
    rows = list(table.values())
    for row in rows:
        rf = row["runs_for"] / (row["balls_for"] / 6) if row["balls_for"] else 0.0
        ra = row["runs_against"] / (row["balls_against"] / 6) if row["balls_against"] else 0.0
        row["nrr"] = round(rf - ra, 3)
        row["form"] = row["form"][-5:]
    rows.sort(key=lambda r: (-r["points"], -r["nrr"], -r["won"], r["team"]))
    for i, row in enumerate(rows, start=1):
        row["position"] = i
    return rows


# ---------------------------------------------------------------------------
# playoffs
# ---------------------------------------------------------------------------

def _winner(match: dict) -> Optional[str]:
    if match.get("status") != "done":
        return None
    winner = match["result"]["winner"]
    if winner == "Tie":
        # A knockout still level after three super overs goes to the higher seed.
        return match["home"]
    return winner


def _loser(match: dict) -> Optional[str]:
    w = _winner(match)
    if w is None:
        return None
    return match["away"] if w == match["home"] else match["home"]


def next_playoffs(mode: str, table: list[dict], matches: list[dict], homes: dict) -> list[dict]:
    """Playoff fixtures that can be scheduled now and are not yet scheduled."""
    league = [m for m in matches if m["stage"] == "league"]
    if mode == "none" or any(m["status"] != "done" for m in league):
        return []
    have = {m["stage"]: m for m in matches if m["stage"] != "league"}
    seeds = [r["team"] for r in table]
    new = []

    def add(stage: str, home: str, away: str):
        if stage not in have:
            new.append({"id": stage, "stage": stage, "round": None, "home": home, "away": away,
                        "venue": homes.get(home) or "Unknown", "status": "scheduled"})

    if mode == "two" or len(seeds) < 4:
        if len(seeds) >= 2:
            add("final", seeds[0], seeds[1])
        return new
    add("qualifier1", seeds[0], seeds[1])
    add("eliminator", seeds[2], seeds[3])
    q1, el = have.get("qualifier1"), have.get("eliminator")
    if q1 and el and _winner(q1) and _winner(el):
        add("qualifier2", _loser(q1), _winner(el))
    q2 = have.get("qualifier2")
    if q1 and q2 and _winner(q1) and _winner(q2):
        add("final", _winner(q1), _winner(q2))
    return new


def champion(matches: list[dict]) -> Optional[str]:
    final = next((m for m in matches if m["stage"] == "final"), None)
    return _winner(final) if final else None


STAGE_LABELS = {"league": "League", "qualifier1": "Qualifier 1", "eliminator": "Eliminator",
                "qualifier2": "Qualifier 2", "final": "Final"}


# ---------------------------------------------------------------------------
# records and awards
# ---------------------------------------------------------------------------

def player_stats(matches: list[dict], owner: dict) -> dict:
    """Season totals per player from the played matches."""
    stats: dict = {}

    def row(name: str) -> dict:
        return stats.setdefault(name, {"player": name, "team": owner.get(name, ""), "matches": set(),
                                       "runs": 0, "balls": 0, "outs": 0, "fours": 0, "sixes": 0,
                                       "fifties": 0, "hundreds": 0, "high": 0,
                                       "bowl_balls": 0, "conceded": 0, "wickets": 0, "best": (0, 0),
                                       "impact": 0.0, "pom": 0})

    for m in matches:
        if m.get("status") != "done":
            continue
        result = m["result"]
        for inn in result["innings"]:
            for b in inn["batting"]:
                r = row(b["Batter"])
                r["matches"].add(m["id"])
                r["runs"] += b["R"]
                r["balls"] += b["B"]
                r["fours"] += b["4s"]
                r["sixes"] += b["6s"]
                r["outs"] += 0 if b["Dismissal"] == "not out" else 1
                r["high"] = max(r["high"], b["R"])
                r["fifties"] += 1 if 50 <= b["R"] < 100 else 0
                r["hundreds"] += 1 if b["R"] >= 100 else 0
            for b in inn["bowling"]:
                r = row(b["Bowler"])
                r["matches"].add(m["id"])
                r["bowl_balls"] += _balls(b["O"])
                r["conceded"] += b["R"]
                r["wickets"] += b["W"]
                if (b["W"], -b["R"]) > (r["best"][0], -r["best"][1]):
                    r["best"] = (b["W"], b["R"])
        for name, value in result.get("impact", {}).items():
            row(name)["impact"] += value
        if result.get("player_of_match"):
            row(result["player_of_match"])["pom"] += 1
    for r in stats.values():
        r["matches"] = len(r["matches"])
        r["sr"] = round(100 * r["runs"] / r["balls"], 1) if r["balls"] else None
        r["average"] = round(r["runs"] / r["outs"], 1) if r["outs"] else None
        r["economy"] = round(6 * r["conceded"] / r["bowl_balls"], 2) if r["bowl_balls"] else None
        r["best"] = f"{r['best'][0]}/{r['best'][1]}"
        r["impact"] = round(r["impact"], 1)
    return stats


def awards(stats: dict, ages: dict, prices: dict) -> list[dict]:
    """IPL-style awards from the season's own simulated matches."""
    players = list(stats.values())
    out = []

    def best(title: str, rule: str, candidates: list, key, show):
        if candidates:
            winner = max(candidates, key=key)
            out.append({"award": title, "rule": rule, "player": winner["player"], "team": winner["team"],
                        "value": show(winner)})

    best("Orange Cap", "Most runs", [p for p in players if p["runs"] > 0],
         lambda p: (p["runs"], p["sr"] or 0), lambda p: f"{p['runs']} runs")
    best("Purple Cap", "Most wickets; fewest runs conceded breaks a tie", [p for p in players if p["wickets"] > 0],
         lambda p: (p["wickets"], -p["conceded"]), lambda p: f"{p['wickets']} wickets")
    best("Most valuable player", "Most runs plus wickets at the measured cost of a wicket",
         players, lambda p: p["impact"], lambda p: f"{p['impact']:.0f} impact")
    best("Super striker", "Highest strike rate, at least 100 balls faced", [p for p in players if p["balls"] >= 100],
         lambda p: p["sr"], lambda p: f"{p['sr']} strike rate")
    best("Most sixes", "Most sixes", [p for p in players if p["sixes"] > 0],
         lambda p: (p["sixes"], p["runs"]), lambda p: f"{p['sixes']} sixes")
    best("Best economy", "Lowest economy, at least 20 overs", [p for p in players if p["bowl_balls"] >= 120],
         lambda p: -p["economy"], lambda p: f"{p['economy']} an over")
    best("Emerging player", "Most impact by a player aged 23 or under",
         [p for p in players if ages.get(p["player"]) is not None and ages[p["player"]] <= 23],
         lambda p: p["impact"], lambda p: f"{p['impact']:.0f} impact, age {ages[p['player']]:.0f}")
    best("Best buy", "Most impact per crore spent at the auction",
         [p for p in players if prices.get(p["player"])],
         lambda p: p["impact"] / (prices[p["player"]] / 100), lambda p: f"{p['impact'] / (prices[p['player']] / 100):.1f} impact a crore")
    return out
