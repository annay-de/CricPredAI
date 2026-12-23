"""Build Data/ipl2027_*.csv from the IPL auction dataset by iplt20players.com
(CC BY 4.0, https://iplt20players.com/data) and its 2027 auction pages.

    python -m auction.tools.ipl2027_data DOWNLOADS

DOWNLOADS holds players.csv (the dataset), players.html (the 2027 auction
list page), auction.html (the auction page) and squads.html (the squads
after the auction). Each player is matched to the name the model knows by Cricsheet ID, and
only by ID: matching on names paired different people (Karthik B Nair with
Karun Nair). Anyone without an ID match plays as a new player with no
record.
"""
from __future__ import annotations

import csv
import html
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "Data"
TEAMS = {"CSK": "Chennai Super Kings", "DC": "Delhi Capitals", "GT": "Gujarat Titans", "KKR": "Kolkata Knight Riders",
         "LSG": "Lucknow Super Giants", "MI": "Mumbai Indians", "PBKS": "Punjab Kings", "RR": "Rajasthan Royals",
         "RCB": "Royal Challengers Bengaluru", "SRH": "Sunrisers Hyderabad"}
# "From" is a country written out (overseas) or an Indian association's
# initials (KSCA, RSPB, CAB...); the USA and UAE are the initialled countries.
OVERSEAS_INITIALS = {"USA", "UAE"}


def tables(path: Path) -> list[tuple[str, list[list[str]]]]:
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", path.read_text(encoding="utf-8", errors="replace"), flags=re.S)
    out = []
    for table in re.findall(r"<table.*?</table>", text, flags=re.S):
        before = re.findall(r"<h[1-4][^>]*>(.*?)</h[1-4]>", text[: text.find(table)], flags=re.S)
        heading = html.unescape(re.sub(r"<[^>]+>", "", before[-1])).strip() if before else ""
        rows = [[html.unescape(re.sub(r"<[^>]+>", "", c)).strip().replace("\xa0", " ")
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)]
                for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, flags=re.S)]
        out.append((heading, rows))
    return out


def id_names() -> dict:
    found: dict = {}
    for name in ["ipl_cricsheet.csv", "world_dataset.csv"]:
        for chunk in pd.read_csv(DATA / name, usecols=["batter", "batter_id", "bowler", "bowler_id"], dtype=str, chunksize=500_000):
            for who, cid in list(zip(chunk["batter"], chunk["batter_id"])) + list(zip(chunk["bowler"], chunk["bowler_id"])):
                if isinstance(cid, str) and cid:
                    found.setdefault(cid, who)
    return found


def matcher(downloads: Path):
    dataset = pd.read_csv(downloads / "players.csv", dtype=str)
    by_name = {r["name"]: r for _, r in dataset.iterrows()}
    ids = id_names()

    def match(name: str) -> tuple[str, str]:
        row = by_name.get(name)
        cid = row["cricsheet_id"] if row is not None and isinstance(row["cricsheet_id"], str) else ""
        if cid and cid in ids:
            return ids[cid], "cricsheet id"
        return "", ""
    return match


def lakh(crore: str) -> int:
    return int(round(float(crore) * 100))


def main(downloads: Path) -> None:
    match = matcher(downloads)
    # the auction list: sold, unsold and not called, in the official order
    rows = []
    for heading, table in tables(downloads / "players.html"):
        header = table[0]
        if "No." not in header or "Base price, ₹ crore" not in header or len(header) < 6:
            continue
        result = "sold" if heading.startswith("Sold") else "unsold" if heading.startswith("Unsold") else "not called"
        col = {h: i for i, h in enumerate(header)}
        if result == "sold" and "Team" not in col:
            continue
        for r in table[1:]:
            if not re.match(r"^[0-9.]+$", r[col["Base price, ₹ crore"]]):
                continue  # no set, price or number on the page: not on the official list
            name = r[col["Player"]]
            origin = r[col["From"]]
            model, how = match(name)
            rows.append({
                "no": int(r[col["No."]]) if r[col["No."]].isdigit() else "", "name": name, "model_name": model, "matched_by": how,
                "set": r[col["Set"]], "base_lakh": lakh(r[col["Base price, ₹ crore"]]), "origin": origin,
                "overseas": "yes" if (origin != origin.upper() and origin != "India") or origin in OVERSEAS_INITIALS else "no",
                "ipl_matches": int(r[col["IPL matches"]] or 0), "result": result,
                "sold_to": TEAMS.get(r[col["Team"]], "") if "Team" in col else "",
                "sold_lakh": lakh(r[col["Sold for, ₹ crore"]]) if "Sold for, ₹ crore" in col else "",
                "team_2026": TEAMS.get(r[col["2026 team"]], "") if "2026 team" in col else "",
            })
    rows.sort(key=lambda x: (x["no"] == "", x["no"] or 0))
    with open(DATA / "ipl2027_auction_list.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)

    # squads kept before the auction (retained or traded), with their prices
    kept = []
    for heading, table in tables(downloads / "squads.html")[1:]:
        team = heading.split(" squad")[0]
        for r in table[1:]:
            name = re.sub(r"\s*\(overseas\)\s*$", "", r[0]).strip()
            if r[2] == "Bought":
                continue
            model, how = match(name)
            kept.append({"team": team, "name": name, "model_name": model, "matched_by": how, "role": r[1],
                         "how": r[2], "price_lakh": lakh(r[3]), "overseas": "yes" if "(overseas)" in r[0] else "no"})
    with open(DATA / "ipl2027_retained.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(kept[0]))
        w.writeheader(); w.writerows(kept)

    # each team's purse going into the auction
    purses = []
    for heading, table in tables(downloads / "auction.html"):
        if heading.startswith("Purse") and table and "Purse, ₹ crore" in table[0] and "Spent, ₹ crore" in table[0]:
            col = {h: i for i, h in enumerate(table[0])}
            for r in table[1:]:
                purses.append({"team": TEAMS[r[col["Team"]]], "purse_lakh": lakh(r[col["Purse, ₹ crore"]]),
                               "spent_lakh": lakh(r[col["Spent, ₹ crore"]]), "left_lakh": lakh(r[col["Purse left, ₹ crore"]])})
            break
    with open(DATA / "ipl2027_purses.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(purses[0]))
        w.writeheader(); w.writerows(purses)
    print(json.dumps({"list": len(rows), "list_matched": sum(1 for r in rows if r["model_name"]),
                      "retained": len(kept), "retained_matched": sum(1 for r in kept if r["model_name"]),
                      "teams": len(purses)}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
