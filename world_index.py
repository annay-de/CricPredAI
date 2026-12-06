"""World player index: every T20 player Cricsheet covers, on the IPL scale.

Builds two committed files from a multi-league delivery CSV
(cricsheet_ingest.py output):

- artifacts/world/players.csv.gz: one row per player per competition with
  batting, bowling and bowling-phase totals, equal-weight and recency-weighted
- artifacts/world/leagues.json: league strength factors

League factors come from players who appear in more than one competition. For
each rate (batting runs per ball, dismissals per ball, runs conceded per
ball, wickets per ball) we fit

    log rate[player, league] = skill[player] + league_effect[league]

by weighted alternating least squares, with the IPL fixed at zero. A player's
record elsewhere is translated into IPL terms by removing the league effect.
This captures both opposition quality and local scoring conditions, which is
what an IPL-equivalent number needs.

    python world_index.py --data Data/world_dataset.csv
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from data_pipeline import NON_DISMISSAL_WICKETS, phase_from_over

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "artifacts" / "world"

FULL_MEMBERS = {
    "India",
    "Australia",
    "England",
    "South Africa",
    "New Zealand",
    "Pakistan",
    "Sri Lanka",
    "West Indies",
    "Bangladesh",
    "Afghanistan",
    "Ireland",
    "Zimbabwe",
}

LEAGUE_NAMES = {
    "ipl": "IPL",
    "psl": "PSL",
    "bbl": "Big Bash",
    "cpl": "CPL",
    "bpl": "BPL",
    "lpl": "LPL",
    "sat": "SA20",
    "ilt": "ILT20",
    "mlc": "MLC",
    "ntb": "T20 Blast",
    "ssm": "Super Smash",
    "sma": "Syed Mushtaq Ali",
    "ctc": "CSA T20",
    "t20i_full": "T20I",
    "t20i_assoc": "T20I associates",
}

METRICS = {
    "bat_run": ("bat_runs", "bat_balls"),
    "bat_out": ("bat_outs", "bat_balls"),
    "bowl_run": ("bowl_runs", "bowl_balls"),
    "bowl_wkt": ("bowl_wkts", "bowl_balls"),
}


def league_of(frame: pd.DataFrame) -> pd.Series:
    prefix = frame["match_id"].astype(str).str.split("_").str[0]
    t20i = prefix.eq("t20s")
    full = frame["batting_team"].isin(FULL_MEMBERS) & frame["bowling_team"].isin(FULL_MEMBERS)
    league = prefix.where(~t20i, np.where(full, "t20i_full", "t20i_assoc"))
    return league


def aggregate(frame: pd.DataFrame, half_life_years: float = 5.0) -> pd.DataFrame:
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.dropna(subset=["date"])
    frame["league"] = league_of(frame)
    reference = frame["date"].max()
    age = (reference - frame["date"]).dt.days.clip(lower=0) / 365.25
    frame["w"] = np.clip(np.power(0.5, age / half_life_years), 0.15, 1.0)
    extra = frame["extra_type"].fillna("").astype(str)
    frame["faced"] = (~extra.str.contains("wide")).astype(int)
    kind = frame["wicket_kind"].fillna("").astype(str).str.lower()
    dismissal = frame["player_out"].notna() & ~kind.isin(NON_DISMISSAL_WICKETS) & kind.ne("")
    frame["out"] = (dismissal & frame["player_out"].astype(str).eq(frame["batter"].astype(str))).astype(int)
    frame["bwkt"] = (
        dismissal & ~kind.isin({"run out", "retired out", "obstructing the field"})
    ).astype(int)
    frame["phase"] = frame["over"].astype(int).map(phase_from_over)

    def ident(name_col: str, id_col: str) -> pd.Series:
        ids = frame[id_col].fillna("").astype(str)
        return ids.where(ids.ne("") & ids.ne("nan"), "name:" + frame[name_col].astype(str))

    frame["bat_key"] = ident("batter", "batter_id")
    frame["bowl_key"] = ident("bowler", "bowler_id")

    bat = frame.assign(
        wf=frame["faced"] * frame["w"],
        wr=frame["runs_batter"] * frame["w"],
        wo=frame["out"] * frame["w"],
    ).groupby(["bat_key", "league"]).agg(
        name=("batter", "last"),
        bat_balls=("faced", "sum"),
        bat_runs=("runs_batter", "sum"),
        bat_outs=("out", "sum"),
        w_bat_balls=("wf", "sum"),
        w_bat_runs=("wr", "sum"),
        w_bat_outs=("wo", "sum"),
        bat_innings=("match_id", "nunique"),
        last_bat=("date", "max"),
        bat_team=("batting_team", "last"),
    )
    bowl = frame.assign(
        wl=frame["valid_ball"] * frame["w"],
        wr=frame["runs_bowler"] * frame["w"],
        wk=frame["bwkt"] * frame["w"],
        pp=frame["valid_ball"] * frame["phase"].eq("powerplay"),
        mid=frame["valid_ball"] * frame["phase"].eq("middle"),
        death=frame["valid_ball"] * frame["phase"].eq("death"),
    ).groupby(["bowl_key", "league"]).agg(
        bname=("bowler", "last"),
        bowl_balls=("valid_ball", "sum"),
        bowl_runs=("runs_bowler", "sum"),
        bowl_wkts=("bwkt", "sum"),
        w_bowl_balls=("wl", "sum"),
        w_bowl_runs=("wr", "sum"),
        w_bowl_wkts=("wk", "sum"),
        pp_balls=("pp", "sum"),
        mid_balls=("mid", "sum"),
        death_balls=("death", "sum"),
        bowl_matches=("match_id", "nunique"),
        last_bowl=("date", "max"),
        bowl_team=("bowling_team", "last"),
    )
    bat.index = bat.index.set_names(["key", "league"])
    bowl.index = bowl.index.set_names(["key", "league"])
    table = bat.join(bowl, how="outer")
    table["name"] = table["name"].fillna(table["bname"])
    table["team"] = table["bat_team"].fillna(table["bowl_team"])
    table["last"] = table[["last_bat", "last_bowl"]].max(axis=1).dt.strftime("%Y-%m-%d")
    table["matches"] = table[["bat_innings", "bowl_matches"]].max(axis=1)
    table = table.drop(columns=["bname", "bat_team", "bowl_team", "last_bat", "last_bowl", "bat_innings", "bowl_matches"])
    numeric = [c for c in table.columns if c not in {"name", "team", "last"}]
    table[numeric] = table[numeric].fillna(0)
    for column in numeric:
        if column.startswith("w_"):
            table[column] = table[column].round(2)
        else:
            table[column] = table[column].astype(int)
    return table.reset_index()


def league_effects(table: pd.DataFrame, shrink_balls: float = 60.0, iterations: int = 60) -> dict:
    """Weighted ALS for log rate = skill[player] + effect[league], IPL = 0."""
    effects = {}
    for metric, (numerator, denominator) in METRICS.items():
        data = table[table[denominator] >= 12][["key", "league", numerator, denominator]].copy()
        league_rate = data.groupby("league")[[numerator, denominator]].sum()
        league_rate = league_rate[numerator] / league_rate[denominator]
        prior = data["league"].map(league_rate)
        # Smooth each rate toward its league mean so zero counts stay finite.
        rate = (data[numerator] + 6.0 * prior) / (data[denominator] + 6.0)
        data["y"] = np.log(rate.clip(lower=1e-4))
        data["wt"] = data[denominator] / (data[denominator] + shrink_balls)
        multi = data.groupby("key")["league"].transform("nunique") > 1
        data = data[multi]
        effect = pd.Series(0.0, index=sorted(data["league"].unique()))
        skill = pd.Series(0.0, index=data["key"].unique())
        for _ in range(iterations):
            residual = data["y"] - data["league"].map(effect)
            skill = (residual * data["wt"]).groupby(data["key"]).sum() / data["wt"].groupby(data["key"]).sum()
            residual = data["y"] - data["key"].map(skill)
            # Light ridge toward zero keeps thinly connected leagues stable.
            effect = (residual * data["wt"]).groupby(data["league"]).sum() / (
                data["wt"].groupby(data["league"]).sum() + 5.0
            )
            if "ipl" in effect:
                effect = effect - effect["ipl"]
        links = data.groupby("league")["key"].nunique()
        effects[metric] = {
            league: {"effect": round(float(value), 4), "shared_players": int(links.get(league, 0))}
            for league, value in effect.items()
        }
    return effects


def build(data: Path, out_dir: Path) -> None:
    columns = [
        "match_id", "date", "innings", "over", "batter", "bowler", "batter_id", "bowler_id",
        "batting_team", "bowling_team", "valid_ball", "runs_batter", "runs_bowler",
        "extra_type", "wicket_kind", "player_out",
    ]
    frame = pd.read_csv(data, usecols=columns, low_memory=False)
    table = aggregate(frame)
    effects = league_effects(table)
    out_dir.mkdir(parents=True, exist_ok=True)
    table.to_csv(out_dir / "players.csv.gz", index=False, compression="gzip")
    summary = (
        table.groupby("league")
        .agg(players=("key", "nunique"), last=("last", "max"))
        .to_dict(orient="index")
    )
    payload = {
        "names": LEAGUE_NAMES,
        "effects": effects,
        "leagues": summary,
        "data_end": str(pd.to_datetime(frame["date"]).max().date()),
        "matches": int(frame["match_id"].nunique()),
        "deliveries": int(len(frame)),
    }
    (out_dir / "leagues.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"{table['key'].nunique():,} players, {len(table):,} player-league rows")
    for metric, values in effects.items():
        print(metric, {k: v["effect"] for k, v in values.items()})


# ---------------------------------------------------------------------------
# runtime: search + IPL-equivalent career totals
# ---------------------------------------------------------------------------

_CACHE: dict = {}


def load_index(root: Path = OUT_DIR) -> tuple[pd.DataFrame, dict] | tuple[None, None]:
    key = str(root)
    if key not in _CACHE:
        players_path = root / "players.csv.gz"
        leagues_path = root / "leagues.json"
        if not players_path.exists() or not leagues_path.exists():
            return None, None
        _CACHE[key] = (
            pd.read_csv(players_path),
            json.loads(leagues_path.read_text(encoding="utf-8")),
        )
    return _CACHE[key]


def directory(table: pd.DataFrame, leagues: dict) -> pd.DataFrame:
    """One row per player for search: name, leagues, matches, latest team."""
    names = leagues.get("names", {})
    grouped = table.groupby("key").agg(
        name=("name", "last"),
        matches=("matches", "sum"),
        last=("last", "max"),
        bat_balls=("bat_balls", "sum"),
        bowl_balls=("bowl_balls", "sum"),
    )
    latest = table.sort_values("last").groupby("key").agg(team=("team", "last"))
    league_list = table.groupby("key")["league"].agg(
        lambda values: ", ".join(names.get(v, v) for v in sorted(set(values)))
    )
    grouped = grouped.join(latest).join(league_list.rename("leagues"))
    duplicate = grouped["name"].duplicated(keep=False)
    grouped["label"] = np.where(
        duplicate,
        grouped["name"] + " (" + grouped["team"].astype(str) + ")",
        grouped["name"],
    )
    return grouped.reset_index().sort_values(["matches"], ascending=False)


def ipl_equivalent(table: pd.DataFrame, leagues: dict, key: str, recent: bool = True) -> dict:
    """Translate one player's records in every competition into IPL terms."""
    rows = table[table["key"] == key]
    effects = leagues.get("effects", {})
    prefix = "w_" if recent else ""

    def effect(metric: str, league: str) -> float:
        return float(effects.get(metric, {}).get(league, {}).get("effect", 0.0))

    totals = dict(
        bat_balls=0.0, bat_runs=0.0, bat_outs=0.0, bowl_balls=0.0, bowl_runs=0.0, bowl_wkts=0.0,
        pp=0.0, mid=0.0, death=0.0, innings=0.0,
    )
    by_league = []
    for row in rows.itertuples(index=False):
        balls = float(getattr(row, f"{prefix}bat_balls"))
        bowl_balls = float(getattr(row, f"{prefix}bowl_balls"))
        totals["bat_balls"] += balls
        totals["bat_runs"] += float(getattr(row, f"{prefix}bat_runs")) * np.exp(-effect("bat_run", row.league))
        totals["bat_outs"] += float(getattr(row, f"{prefix}bat_outs")) * np.exp(-effect("bat_out", row.league))
        totals["bowl_balls"] += bowl_balls
        totals["bowl_runs"] += float(getattr(row, f"{prefix}bowl_runs")) * np.exp(-effect("bowl_run", row.league))
        totals["bowl_wkts"] += float(getattr(row, f"{prefix}bowl_wkts")) * np.exp(-effect("bowl_wkt", row.league))
        totals["pp"] += float(row.pp_balls)
        totals["mid"] += float(row.mid_balls)
        totals["death"] += float(row.death_balls)
        totals["innings"] += float(row.matches)
        by_league.append(
            {
                "League": leagues.get("names", {}).get(row.league, row.league),
                "Matches": int(row.matches),
                "Runs": int(row.bat_runs),
                "SR": round(100 * row.bat_runs / row.bat_balls, 1) if row.bat_balls else None,
                "Wkts": int(row.bowl_wkts),
                "Econ": round(6 * row.bowl_runs / row.bowl_balls, 2) if row.bowl_balls else None,
                "Last": row.last,
            }
        )
    phase_total = totals["pp"] + totals["mid"] + totals["death"]
    shares = (
        {
            "powerplay": totals["pp"] / phase_total,
            "middle": totals["mid"] / phase_total,
            "death": totals["death"] / phase_total,
        }
        if phase_total >= 30
        else None
    )
    return {"totals": totals, "phase_shares": shares, "by_league": by_league}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "Data" / "world_dataset.csv")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    build(args.data, args.out)


if __name__ == "__main__":
    main()
