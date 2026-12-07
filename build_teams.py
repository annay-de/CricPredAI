"""Latest XI and season squad for every IPL franchise, from Cricsheet.

Writes artifacts/teams.json: for each franchise, its most recent playing XI in
batting order (order of appearance, then the players who did not bat), the
bowlers it used in that match, the Impact Player substitute when one played,
and every player it used that season.

    python build_teams.py --zip <cricsheet ipl_json.zip>
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from data_pipeline import canonicalize_team, canonicalize_venue

ROOT = Path(__file__).resolve().parent


def match_lineups(data: dict) -> dict:
    info = data.get("info", {})
    players = info.get("players", {})
    out = {}
    for innings in data.get("innings", []):
        if innings.get("super_over"):
            continue
        team = innings.get("team")
        other = next((t for t in players if t != team), None)
        order = []
        for over in innings.get("overs", []):
            for delivery in over.get("deliveries", []):
                for name in (delivery.get("batter"), delivery.get("non_striker")):
                    if name and name not in order:
                        order.append(name)
                if other:
                    out.setdefault(other, {"order": [], "bowlers": []})
                    bowler = delivery.get("bowler")
                    if bowler and bowler not in out[other]["bowlers"]:
                        out[other]["bowlers"].append(bowler)
        out.setdefault(team, {"order": [], "bowlers": []})["order"] = order
    result = {}
    for team, roster in players.items():
        lineup = out.get(team, {"order": [], "bowlers": []})
        order = [p for p in lineup["order"] if p in roster]
        rest = [p for p in roster if p not in order]
        full = order + rest
        # Twelve listed: someone came on as Impact Player. Keep the XI that
        # batted plus bowlers, and report the extra as the substitute.
        xi, substitute = full[:11], None
        if len(full) > 11:
            used = set(order) | set(lineup["bowlers"])
            unused = [p for p in full if p not in used]
            if unused:
                xi = [p for p in full if p != unused[-1]][:11]
                substitute = None
            else:
                xi, substitute = full[:11], full[11]
        result[team] = {"xi": xi, "bowlers": lineup["bowlers"], "substitute": substitute, "players": roster}
    return result


def build(zip_path: Path, season: int | None) -> dict:
    matches = []
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if not name.endswith(".json"):
                continue
            data = json.loads(archive.read(name))
            dates = data.get("info", {}).get("dates") or [""]
            matches.append((str(dates[0]), data))
    matches.sort(key=lambda item: item[0])
    latest_season = season or int(matches[-1][0][:4])
    teams: dict = {}
    for date, data in matches:
        if not date.startswith(str(latest_season)):
            continue
        for team, lineup in match_lineups(data).items():
            key = canonicalize_team(team)
            entry = teams.setdefault(key, {"squad": []})
            entry.update({"date": date, "xi": lineup["xi"], "bowlers": lineup["bowlers"], "substitute": lineup["substitute"]})
            for player in lineup["players"]:
                if player not in entry["squad"]:
                    entry["squad"].append(player)
    last_info = matches[-1][1].get("info", {})
    final = {
        "date": matches[-1][0],
        "venue": canonicalize_venue(last_info.get("venue"), last_info.get("city")),
        "teams": [canonicalize_team(t) for t in last_info.get("teams", [])],
    }
    return {"season": latest_season, "teams": dict(sorted(teams.items())), "final": final}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--season", type=int, default=None)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "teams.json")
    args = parser.parse_args()
    payload = build(args.zip, args.season)
    args.out.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    for team, entry in payload["teams"].items():
        print(team, entry["date"], len(entry["xi"]), len(entry["bowlers"]), entry["substitute"], len(entry["squad"]))


if __name__ == "__main__":
    main()
