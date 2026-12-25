"""Rebuild the context datasets in Data/ from their public sources.

    python context_data.py --zip <cricsheet ipl_json.zip> --work work/context

Outputs (all small, committed in Data/):
- player_dob.csv      birth dates. Cricsheet register (https://cricsheet.org/register/)
                      gives each player's ESPNcricinfo ID; Wikidata (P2697 -> P569,
                      https://query.wikidata.org) gives the birth date. Dates that
                      imply an age under 13 or over 50 at any match are blanked.
- match_weather.csv   weather at the ground during each innings, from the nearest
                      Meteostat station with records (https://meteostat.net, bulk
                      hourly data, CC BY-NC 4.0). Innings windows: evening games
                      19:30-22:45 local, afternoon games 15:30-18:45; on a
                      double-header day the lower match number is the afternoon game.
- match_captains.csv  captain of each side in each match. Wikipedia's "List of
                      Indian Premier League captains" gives every captain, team and
                      span; a match's captain is the listed captain in that XI.
                      When two listed captains played, the season page's captain
                      table (2020, 2024-2026) settles it; otherwise it stays blank.
- player_nationality.csv  country each IPL player represents, for the auction's
                      overseas limits: the national side in men's T20Is, ODIs and
                      Tests (https://cricsheet.org/downloads/); else India for
                      Syed Mushtaq Ali Trophy players
                      (open to Indian players only); else Wikidata "country for
                      sport" (P1532) or citizenship (P27), found by the
                      ESPNcricinfo ID through the Wikidata API.
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import math
import re
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "Data"
UA = {"User-Agent": "CricPredAI/1.0 (https://github.com/annay-de/CricPredAI; research)"}
WIKI = "https://en.wikipedia.org/api/rest_v1/page/html/"
OFFSETS = {"Abu Dhabi": 4.0, "Dubai": 4.0, "Sharjah": 4.0, "Bloemfontein": 2.0, "Cape Town": 2.0, "Centurion": 2.0,
           "Durban": 2.0, "East London": 2.0, "Johannesburg": 2.0, "Kimberley": 2.0, "Port Elizabeth": 2.0}
WINDOWS = {0: {1: (19.5, 21.0), 2: (21.25, 22.75)}, 1: {1: (15.5, 17.0), 2: (17.25, 18.75)}}
TEAM_ABBR = {"CSK": ["Chennai Super Kings"], "MI": ["Mumbai Indians"],
             "RCB": ["Royal Challengers Bangalore", "Royal Challengers Bengaluru"], "KKR": ["Kolkata Knight Riders"],
             "DC": ["Delhi Daredevils", "Delhi Capitals"], "DCH": ["Deccan Chargers"], "SRH": ["Sunrisers Hyderabad"],
             "RR": ["Rajasthan Royals"], "KXIP": ["Kings XI Punjab", "Punjab Kings"], "PBKS": ["Kings XI Punjab", "Punjab Kings"],
             "GT": ["Gujarat Titans"], "LSG": ["Lucknow Super Giants"], "GL": ["Gujarat Lions"], "KTK": ["Kochi Tuskers Kerala"],
             "PWI": ["Pune Warriors"], "RPS": ["Rising Pune Supergiant", "Rising Pune Supergiants"]}


def fetch(url: str, data: bytes | None = None, accept: str | None = None, tries: int = 12) -> bytes:
    headers = dict(UA)
    if accept:
        headers["Accept"] = accept
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=120) as r:
                return r.read()
        except Exception as exc:  # rate limits: back off and retry
            if "404" in str(exc):
                raise
            time.sleep(15 * (k + 1))
    raise RuntimeError(f"could not fetch {url}")


def norm(value: str) -> str:
    return re.sub(r"[^a-z ]", "", unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode().lower()).strip()


def match_info(zip_path: Path) -> pd.DataFrame:
    rows = []
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            if not name.endswith(".json"):
                continue
            info = json.loads(z.read(name))["info"]
            event = info.get("event", {})
            rows.append({"match_id": "ipl_" + Path(name).stem, "date": info["dates"][0], "city": info.get("city"),
                         "venue": info.get("venue"), "match_number": event.get("match_number"), "players": info["players"]})
    frame = pd.DataFrame(rows)
    frame.loc[frame["city"].isna() & frame["venue"].str.contains("Dubai"), "city"] = "Dubai"
    frame.loc[frame["city"].isna() & frame["venue"].str.contains("Sharjah"), "city"] = "Sharjah"
    return frame


def birth_dates(work: Path) -> None:
    register = pd.read_csv(io.BytesIO(fetch("https://cricsheet.org/register/people.csv")), dtype=str)
    query = "SELECT ?cid ?dob WHERE { ?p wdt:P2697 ?cid ; wdt:P569 ?dob . }"
    raw = fetch("https://query.wikidata.org/sparql", urllib.parse.urlencode({"query": query}).encode(), "text/csv")
    dob = pd.read_csv(io.BytesIO(raw), dtype=str)
    dob["dob"] = dob["dob"].str[:10]
    dob = dob.drop_duplicates("cid").set_index("cid")["dob"]
    ids, dates = set(), []
    for f in ["ipl_cricsheet.csv", "world_dataset.csv"]:
        x = pd.read_csv(DATA / f, usecols=["date", "batter_id", "bowler_id"], dtype=str)
        ids |= set(x["batter_id"].dropna()) | set(x["bowler_id"].dropna())
        for c in ["batter_id", "bowler_id"]:
            y = x[["date", c]].dropna().drop_duplicates()
            y.columns = ["date", "pid"]
            dates.append(y)
    people = register[register["identifier"].isin(ids)].copy()
    people["dob"] = people["key_cricinfo"].map(dob)
    for k in ["key_cricinfo_2", "key_cricinfo_3"]:
        people.loc[people["dob"].isna(), "dob"] = people.loc[people["dob"].isna(), k].map(dob)
    born = dict(zip(people["identifier"], pd.to_datetime(people["dob"], errors="coerce")))
    ages = pd.concat(dates).drop_duplicates()
    ages["age"] = (pd.to_datetime(ages["date"]) - ages["pid"].map(born)).dt.days / 365.25
    span = ages.groupby("pid")["age"].agg(["min", "max"])
    bad = span[(span["max"] > 50) | (span["min"] < 13)].index
    people.loc[people["identifier"].isin(bad), "dob"] = ""
    out = people[["identifier", "name", "key_cricinfo", "dob"]].rename(columns={"identifier": "player_id"})
    out.sort_values("name").to_csv(DATA / "player_dob.csv", index=False)
    print("player_dob.csv:", (out["dob"].fillna("") != "").sum(), "of", len(out), "with a date")


INTERNATIONAL_ARCHIVES = ["t20s_male_json.zip", "odis_male_json.zip", "tests_male_json.zip"]


def international_teams(work: Path) -> dict[str, list]:
    """National sides each player has played for in men's T20Is, ODIs and
    Tests (Cricsheet archives), most matches last."""
    counts: dict[tuple, int] = {}
    for archive in INTERNATIONAL_ARCHIVES:
        path = work / archive
        if not path.exists():
            path.write_bytes(fetch(f"https://cricsheet.org/downloads/{archive}"))
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if not name.endswith(".json"):
                    continue
                info = json.loads(z.read(name))["info"]
                registry = info.get("registry", {}).get("people", {})
                for team, players in info.get("players", {}).items():
                    if team == "ICC World XI" or "XI" in team.split():
                        continue
                    for player in players:
                        pid = registry.get(player)
                        if pid:
                            counts[(pid, team)] = counts.get((pid, team), 0) + 1
    by_player: dict[str, list] = {}
    for (pid, team), n in sorted(counts.items(), key=lambda item: item[1]):
        by_player.setdefault(pid, []).append(team)
    return by_player


def wikidata_countries(keys: list[str]) -> dict[str, set]:
    """Country for sport (P1532), else citizenship (P27), by ESPNcricinfo ID.
    Two small queries a minute apart: the query service throttles hard."""
    values = " ".join(f'"{k}"' for k in keys)
    found: dict[str, dict] = {}
    for prop in ["P1532", "P27"]:
        query = (f"SELECT ?cid ?label WHERE {{ VALUES ?cid {{ {values} }} ?p wdt:P2697 ?cid ; wdt:{prop} ?c . "
                 "?c rdfs:label ?label . FILTER(lang(?label) = 'en') }")
        raw = fetch("https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": query}), None, "text/csv", tries=5)
        for row in pd.read_csv(io.BytesIO(raw), dtype=str).itertuples(index=False):
            found.setdefault(row.cid, {}).setdefault(prop, set()).add(row.label)
        time.sleep(70)
    return {cid: (v.get("P1532") or v.get("P27")) for cid, v in found.items()}


def nationality(work: Path) -> None:
    """Country each IPL player represents, for the auction's overseas limits.

    1. Men's internationals (T20I, ODI, Test; Cricsheet): the national side a
       player played for (India if India is among them, else the most matches).
    2. Syed Mushtaq Ali Trophy, which only Indian players may play: India.
    3. Otherwise Wikidata via the ESPNcricinfo ID. No answer stays blank.
    """
    by_player = international_teams(work)
    w = pd.read_csv(DATA / "world_dataset.csv", usecols=["competition", "batter_id", "bowler_id"], dtype=str)
    smat = w[w["competition"].fillna("").str.contains("Syed Mushtaq Ali")]
    domestic = set(smat["batter_id"]) | set(smat["bowler_id"])

    ipl = pd.read_csv(DATA / "ipl_cricsheet.csv", usecols=["batter", "batter_id", "bowler", "bowler_id"], dtype=str)
    people = pd.concat([
        ipl[["batter_id", "batter"]].set_axis(["player_id", "name"], axis=1),
        ipl[["bowler_id", "bowler"]].set_axis(["player_id", "name"], axis=1),
    ]).drop_duplicates("player_id")
    register = pd.read_csv(io.BytesIO(fetch("https://cricsheet.org/register/people.csv")), dtype=str).set_index("identifier")
    people["key_cricinfo"] = people["player_id"].map(register["key_cricinfo"])

    def from_data(pid: str) -> tuple[str, str]:
        teams = by_player.get(pid)
        if teams:
            return ("India" if "India" in teams else teams[-1]), "international"
        if pid in domestic:
            return "India", "domestic"
        return "", ""

    people[["country", "source"]] = [from_data(pid) for pid in people["player_id"]]
    missing = people.loc[people["country"] == "", "key_cricinfo"].dropna().tolist()
    if missing:
        try:
            answers = wikidata_countries(missing)
        except (RuntimeError, KeyError) as exc:
            print("Wikidata unavailable:", exc)
            answers = {}
        for i in people.index[people["country"] == ""]:
            names = answers.get(people.at[i, "key_cricinfo"])
            if names:
                people.at[i, "country"] = "India" if "India" in names else sorted(names)[0]
                people.at[i, "source"] = "wikidata"
    people = people.sort_values("name")
    people[["player_id", "name", "key_cricinfo", "country", "source"]].to_csv(DATA / "player_nationality.csv", index=False)
    print("player_nationality.csv:", (people["country"] != "").sum(), "of", len(people), "with a country;",
          people["source"].value_counts().to_dict())


def _distance(a, b, c, d):
    return 6371 * 2 * math.asin(math.sqrt(math.sin(math.radians(c - a) / 2) ** 2 + math.cos(math.radians(a))
                                          * math.cos(math.radians(c)) * math.sin(math.radians(d - b) / 2) ** 2))


def weather(info: pd.DataFrame, work: Path) -> None:
    stations = json.load(gzip.open(io.BytesIO(fetch("https://bulk.meteostat.net/v2/stations/lite.json.gz"))))
    (work / "ms").mkdir(parents=True, exist_ok=True)
    cities = {}
    for city in sorted(info["city"].dropna().unique()):
        country = "ZA" if OFFSETS.get(city) == 2.0 else "AE" if OFFSETS.get(city) == 4.0 else "IN"
        name = {"Bangalore": "Bengaluru", "New Chandigarh": "Chandigarh", "Port Elizabeth": "Gqeberha"}.get(city, city)
        res = json.loads(fetch("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({"name": name, "count": 10})))
        place = next(r for r in res["results"] if r.get("country_code") == country)
        dates = set(info.loc[info["city"] == city, "date"])
        best = None
        candidates = sorted((_distance(place["latitude"], place["longitude"], s["location"]["latitude"], s["location"]["longitude"]), s["id"])
                            for s in stations if s.get("location", {}).get("latitude") is not None
                            and ((s.get("inventory") or {}).get("hourly") or {}).get("start"))
        for dist, sid in candidates:
            if dist > 150:
                break
            path = work / "ms" / f"{sid}.csv.gz"
            if not path.exists():
                try:
                    path.write_bytes(fetch(f"https://bulk.meteostat.net/v2/hourly/{sid}.csv.gz", tries=2))
                except Exception:
                    continue
            h = pd.read_csv(path, header=None, usecols=[0, 1, 2, 3], names=["date", "hour", "temp", "dwpt"])
            coverage = h[h["date"].isin(dates)].dropna()["date"].nunique() / len(dates)
            if best is None or coverage > best[1] + 0.05:
                best = (sid, coverage)
            if coverage > 0.9:
                break
        cities[city] = best[0]
    info = info.copy()
    info["mid"] = info["match_id"].str.replace("ipl_", "").astype(int)
    info["order"] = info.sort_values(["date", "match_number", "mid"]).groupby("date").cumcount()
    info["day_game"] = ((info.groupby("date")["match_id"].transform("size") == 2) & (info["order"] == 0)).astype(int)
    cache, rows = {}, []
    for r in info.itertuples(index=False):
        sid = cities[r.city]
        if sid not in cache:
            x = pd.read_csv(work / "ms" / f"{sid}.csv.gz", header=None, usecols=[0, 1, 2, 3, 4, 5, 8],
                            names=["date", "hour", "temp", "dwpt", "rhum", "prcp", "wspd"])
            x["ts"] = pd.to_datetime(x["date"]) + pd.to_timedelta(x["hour"], unit="h")
            cache[sid] = x.set_index("ts").sort_index()
        x = cache[sid]
        for innings in (1, 2):
            a, b = WINDOWS[r.day_game][innings]
            offset = OFFSETS.get(r.city, 5.5)
            start = pd.Timestamp(r.date) + pd.Timedelta(hours=a - offset) - pd.Timedelta(minutes=90)
            end = pd.Timestamp(r.date) + pd.Timedelta(hours=b - offset) + pd.Timedelta(minutes=90)
            w = x.loc[start:end]
            rows.append({"match_id": r.match_id, "innings": innings, "day_game": r.day_game, "city": r.city, "station": sid,
                         "temp": w["temp"].mean(), "dew_point": w["dwpt"].mean(), "humidity": w["rhum"].mean(),
                         "wind": w["wspd"].mean(), "rain": w["prcp"].sum(min_count=1)})
    out = pd.DataFrame(rows)
    out["dew_spread"] = out["temp"] - out["dew_point"]
    out.round(3).to_csv(DATA / "match_weather.csv", index=False)
    print("match_weather.csv:", round(out["temp"].notna().mean(), 3), "of innings with readings")


def captains(info: pd.DataFrame, work: Path) -> None:
    html = fetch(WIKI + "List_of_Indian_Premier_League_captains").decode()
    table = pd.read_html(io.StringIO(html))[1]
    table["Player"] = table["Player"].str.replace(r"\[.*?\]", "", regex=True).str.strip()
    register = pd.read_csv(io.BytesIO(fetch("https://cricsheet.org/register/people.csv")), dtype=str)
    ipl = pd.read_csv(DATA / "ipl_cricsheet.csv", usecols=["batter", "batter_id", "bowler", "bowler_id"], dtype=str)
    ids = pd.concat([ipl[["batter", "batter_id"]].set_axis(["name", "id"], axis=1),
                     ipl[["bowler", "bowler_id"]].set_axis(["name", "id"], axis=1)]).drop_duplicates()
    ids = ids.merge(register[["identifier", "key_cricinfo"]], left_on="id", right_on="identifier")
    values = " ".join(f'"{c}"' for c in ids["key_cricinfo"].dropna().unique())
    query = (f"SELECT ?cid ?label ?alias WHERE {{ VALUES ?cid {{ {values} }} ?p wdt:P2697 ?cid . ?p rdfs:label ?label "
             "FILTER(lang(?label)='en') OPTIONAL { ?p skos:altLabel ?alias FILTER(lang(?alias)='en') } }")
    labels = pd.read_csv(io.BytesIO(fetch("https://query.wikidata.org/sparql", urllib.parse.urlencode({"query": query}).encode(), "text/csv")), dtype=str)
    lookup: dict = {}
    for r in labels.itertuples(index=False):
        for v in (r.label, r.alias):
            if isinstance(v, str):
                lookup.setdefault(norm(v), set()).add(r.cid)
    cid_name = dict(zip(ids["key_cricinfo"], ids["name"]))
    for r in ids.itertuples(index=False):
        lookup.setdefault(norm(r.name), set()).add(r.key_cricinfo)
    for full, short in {"k l rahul": "KL Rahul", "sachin tendulkar": "SR Tendulkar", "v v s laxman": "VVS Laxman"}.items():
        key = next((c for c, n in cid_name.items() if n == short), None)
        if key:
            lookup[full] = {key}
    rows = []
    for r in table.itertuples(index=False):
        found = lookup.get(norm(r.Player), set())
        if len(found) != 1:
            print("unmatched captain:", r.Player)
            continue
        for abbr in str(r[5]).split():
            rows.append({"captain": cid_name[next(iter(found))], "team_abbr": abbr, "first": int(r.First), "last": int(r.Last)})
    listed = pd.DataFrame(rows)
    start = {}
    for season in (2020, 2024, 2025, 2026):
        page = fetch(WIKI + f"{season}_Indian_Premier_League").decode()
        for t in pd.read_html(io.StringIO(page)):
            cols = [str(c) for c in t.columns]
            col = next((c for c in cols if c.lower().startswith("captain")), None)
            if col and "Team" in cols:
                for row in t.to_dict("records"):
                    found = lookup.get(norm(re.sub(r"\[.*?\]", "", str(row[col]))), set())
                    if len(found) == 1:
                        start[(season, str(row["Team"]))] = cid_name[next(iter(found))]
                break
        time.sleep(5)
    alias = {"Royal Challengers Bangalore": "Royal Challengers Bengaluru", "Kings XI Punjab": "Punjab Kings", "Delhi Daredevils": "Delhi Capitals"}
    out = []
    for r in info.itertuples(index=False):
        season = int(str(r.date)[:4])
        for team, xi in r.players.items():
            cands = sorted({c.captain for c in listed.itertuples() if team in TEAM_ABBR[c.team_abbr] and c.first <= season <= c.last and c.captain in xi})
            captain = cands[0] if len(cands) == 1 else ""
            if not captain:
                pick = start.get((season, alias.get(team, team))) or start.get((season, team))
                captain = pick if pick in cands else ""
            out.append({"match_id": r.match_id, "date": r.date, "team": team, "captain": captain, "candidates": "|".join(cands)})
    frame = pd.DataFrame(out)
    frame.to_csv(DATA / "match_captains.csv", index=False)
    print("match_captains.csv:", round((frame["captain"] != "").mean(), 3), "of team-matches with a captain")


def full_names(work: Path) -> None:
    """Each player's common full name (Sunil Narine for SP Narine): the English
    Wikidata label of the item with that ESPNcricinfo ID (P2697). Players
    without one keep their Cricsheet name. Writes Data/player_names.csv."""
    people = pd.read_csv(DATA / "player_dob.csv", dtype=str)
    ipl = pd.read_csv(DATA / "ipl_cricsheet.csv", usecols=["batter", "bowler"], dtype=str)
    people = people[people["name"].isin(set(ipl["batter"]) | set(ipl["bowler"]))].copy()
    keys = people["key_cricinfo"].dropna().unique().tolist()
    found: dict[str, str] = {}
    for start in range(0, len(keys), 150):
        values = " ".join(f'"{k}"' for k in keys[start:start + 150])
        query = (f"SELECT ?cid ?label WHERE {{ VALUES ?cid {{ {values} }} ?p wdt:P2697 ?cid . "
                 "?p rdfs:label ?label FILTER(lang(?label)='en') }")
        raw = fetch("https://query.wikidata.org/sparql", urllib.parse.urlencode({"query": query}).encode(), "text/csv", tries=4)
        for r in pd.read_csv(io.BytesIO(raw), dtype=str).itertuples(index=False):
            label = re.sub(r"\s*\(.*?\)", "", str(r.label)).strip()
            if label:
                found.setdefault(r.cid, label)
        time.sleep(1)
    # Second source: Cricsheet's register of name variants (Chris Gayle for
    # CH Gayle), the longest variant that spells out the first name.
    variants = pd.read_csv(io.BytesIO(fetch("https://cricsheet.org/register/names.csv")), dtype=str)
    spelled: dict[str, str] = {}
    for r in variants.itertuples(index=False):
        words = str(r.name).split()
        if len(words) >= 2 and len(words[0].strip(".")) > 2 and not words[0].isupper():
            if len(r.name) > len(spelled.get(r.identifier, "")):
                spelled[r.identifier] = r.name
    def best(pid, key, name):
        if isinstance(key, str) and key in found:
            return found[key]
        return spelled.get(pid, name)
    people["full_name"] = [best(pid, k, n) for pid, k, n in zip(people["player_id"], people["key_cricinfo"], people["name"])]
    people[["player_id", "name", "full_name"]].to_csv(DATA / "player_names.csv", index=False)
    print("full names:", sum(people["full_name"] != people["name"]), "of", len(people))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=False, help="Cricsheet ipl_json.zip")
    parser.add_argument("--work", type=Path, default=ROOT / "work" / "context")
    parser.add_argument("--only", choices=["dob", "weather", "captains", "nationality", "names"], default=None)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    info = match_info(args.zip) if args.only not in ("nationality", "names") else None
    if args.only in (None, "dob"):
        birth_dates(args.work)
    if args.only in (None, "weather"):
        weather(info, args.work)
    if args.only in (None, "captains"):
        captains(info, args.work)
    if args.only in (None, "nationality"):
        nationality(args.work)
    if args.only in (None, "names"):
        full_names(args.work)


if __name__ == "__main__":
    main()
