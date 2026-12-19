"""Out-of-sample evaluation on an unseen IPL season.

Models are trained with train_models.py --cutoff (here: everything before
2026), then judged on the 2026 season they never saw, at two levels:

1. Per ball: log loss of the outcome distribution on every 2026 delivery,
   for each model, with and without the simulator's post-hoc layers
   (player matchups, batting position, style matchups, head-to-head).
2. Per match: every 2026 match is simulated with the XIs, batting orders,
   bowlers and venue that actually played. We score the first-innings total
   distribution (bias, interval coverage, CRPS) and the pre-match win
   probability (Brier, log loss) against what happened.

Variants separate the contribution of era handling:
- full: the model with era features, told it is the 2026 environment
- era_blind: the same model, told it is a pre-Impact-Player season
- no_era_model: a model trained without era features at all

    python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/holdout_full \
        --profiles modern --cutoff 2026-01-01
    python train_models.py --data Data/ipl_cricsheet.csv --artifacts work/holdout_noera \
        --profiles modern --cutoff 2026-01-01 --drop-features impact_era env_rpo --skip-win-model
    python evaluate_holdout.py --zip <ipl_json.zip>
"""
from __future__ import annotations

import argparse
import json
import zipfile
import zlib
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import log_loss

from data_pipeline import OUTCOMES, prepare_deliveries
from engine import Conditions, TeamPlan, simulate_match_batch
from simulator import default_era, load_artifacts

ROOT = Path(__file__).resolve().parent


def crps(samples: np.ndarray, observed: float) -> float:
    samples = np.sort(np.asarray(samples, dtype=float))
    n = len(samples)
    term1 = np.mean(np.abs(samples - observed))
    term2 = np.sum((2 * np.arange(1, n + 1) - n - 1) * samples) / (n * n)
    return float(term1 - term2)


def match_rosters(zip_path: Path, season: int) -> dict:
    rosters = {}
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if not name.endswith(".json"):
                continue
            data = json.loads(archive.read(name))
            info = data.get("info", {})
            dates = info.get("dates") or [""]
            if not str(dates[0]).startswith(str(season)):
                continue
            rosters[f"ipl_{Path(name).stem}"] = {
                "players": info.get("players", {}),
                "toss": info.get("toss", {}),
                "winner": (info.get("outcome") or {}).get("winner"),
                "eliminator": (info.get("outcome") or {}).get("eliminator"),
            }
    return rosters


def team_from_match(frame: pd.DataFrame, team: str, roster: list[str], meta: dict | None = None) -> TeamPlan:
    batting = frame[frame["batting_team"] == team].sort_values(["innings", "_row_order"])
    order = []
    for row in batting.itertuples(index=False):
        for player in (row.batter, getattr(row, "non_striker", row.batter)):
            if player not in order:
                order.append(player)
    for player in roster:
        if player not in order:
            order.append(player)
    bowling = frame[frame["bowling_team"] == team]
    pool = list(dict.fromkeys(bowling["bowler"].tolist()))
    # Keep the batting order at most 11 deep: an impact substitute who did not
    # bat is still a bowler, but does not lengthen the batting order.
    batted = [p for p in order if p in set(batting["batter"]) | set(batting.get("non_striker", []))]
    tail = [p for p in order if p not in batted]
    order = (batted + tail)[: max(11, len(batted))]
    if meta is not None:
        # Pre-match knowledge only: rank the XI's bowling options from history,
        # instead of using the bowlers who turned out to bowl.
        from simulator import resolve_bowling_options

        squad = list(dict.fromkeys(order + [p for p in roster if p not in order]))
        pool = resolve_bowling_options(squad, None, meta)
    return TeamPlan(team, order, pool, captain=match_captain(str(frame["match_id"].iloc[0]), team))


_CAPTAINS: dict | None = None


def match_captain(match_id: str, team: str) -> str | None:
    """The side's captain in that match (known before it starts)."""
    global _CAPTAINS
    if _CAPTAINS is None:
        path = ROOT / "Data" / "match_captains.csv"
        _CAPTAINS = {}
        if path.exists():
            frame = pd.read_csv(path, dtype=str).fillna("")
            _CAPTAINS = {(r.match_id, r.team): r.captain for r in frame.itertuples(index=False) if r.captain}
    return _CAPTAINS.get((match_id, team))


def ball_level(frame, artifacts: Path, full_frame, season, strengths: dict, label: str, bias: dict | None = None) -> tuple[list[dict], dict]:
    from tune_layers import LAYERS, TUNABLE_LAYERS, apply_bias_score, defaults, layer_tensor, prepare, score

    rows = []
    meta = None
    for model in ("calibrated_blend", "xgboost", "sgd_logistic", "baseline_prior"):
        meta, ctx, base, _ = prepare(artifacts, full_frame, frame, season, model)
        tensor = layer_tensor(ctx, frame)
        truth = frame["outcome"]
        default = defaults()
        for layers, values in (
            ("model", {layer: 0.0 if layer in TUNABLE_LAYERS else 1.0 for layer in LAYERS}),
            ("all_layers", default),
            ("tuned_layers", {**default, **strengths}),
        ):
            rows.append({"variant": label, "model": model, "layers": layers, "log_loss": score(base, tensor, values, truth)})
            print(rows[-1], flush=True)
        if bias and model == "calibrated_blend":
            rows.append({"variant": label, "model": model, "layers": "tuned_calibrated",
                         "log_loss": apply_bias_score(base, tensor, {**default, **strengths}, bias, truth)})
            print(rows[-1], flush=True)
    return rows, meta


def apply_strengths(meta: dict, strengths: dict, reference: float, bias: dict | None = None) -> dict:
    meta = dict(meta)
    meta["layer_strengths"] = dict(strengths)
    meta["class_bias"] = dict(bias or {})
    if SIM_CALIBRATION:
        meta["sim_calibration"] = dict(SIM_CALIBRATION)
    meta.setdefault("reference_rpo", reference)
    if not meta.get("reference_rpo"):
        meta["reference_rpo"] = reference
    return meta


def add_season_tables(meta: dict, frame: pd.DataFrame, season: int) -> dict:
    if meta.get("season_freq"):
        return meta
    from data_pipeline import season_outcome_tables

    history = frame[frame["date"] < pd.Timestamp(f"{season}-01-01")]
    age = (history["date"].max() - history["date"]).dt.days.clip(lower=0) / 365.25
    weights = np.clip(np.power(0.5, age / 5.0), 0.15, 1.0)
    meta = dict(meta)
    meta["season_freq"], meta["reference_freq"] = season_outcome_tables(history, weights)
    return meta


PLAYER_ROWS: list[dict] = []
PRE_MATCH = True
SIM_CALIBRATION: dict = {}


def match_level(frame, rosters, models, meta, model_name, era, sims, label) -> pd.DataFrame:
    records = []
    for match_id, match in frame.groupby("match_id", sort=False):
        roster = rosters.get(match_id)
        if roster is None or match["innings"].nunique() < 2:
            continue
        first = match[match["innings"] == 1]
        second = match[match["innings"] == 2]
        team_first = first["batting_team"].iloc[0]
        team_second = second["batting_team"].iloc[0]
        plan_first = team_from_match(match, team_first, roster["players"].get(team_first, []), meta if PRE_MATCH else None)
        plan_second = team_from_match(match, team_second, roster["players"].get(team_second, []), meta if PRE_MATCH else None)
        if len(plan_first.bowlers) < 3 or len(plan_second.bowlers) < 3:
            continue
        # Use the real toss: the decision is a model feature, and most sides
        # batting first were sent in rather than choosing to bat.
        toss = roster.get("toss") or {}
        if toss.get("winner") == team_first and toss.get("decision") == "bat":
            toss_winner, toss_decision = team_first, "bat"
        elif toss.get("winner") == team_second and toss.get("decision") == "field":
            toss_winner, toss_decision = team_second, "field"
        else:
            toss_winner, toss_decision = team_first, "bat"
        conditions = Conditions(
            venue=str(match["venue"].iloc[0]),
            toss_winner=toss_winner,
            toss_decision=toss_decision,
            impact_rule=False,
            impact_era=era["impact_era"],
            env_rpo=era["env_rpo"],
        )
        # Distinct random streams for every match; shared streams would make
        # season-level averages rest on only `sims` independent draws.
        base_seed = 7_000_000 + 1000 * (zlib.crc32(str(match_id).encode()) % 100_000)
        batch = simulate_match_batch(
            plan_first, plan_second, models, meta, model_name, conditions, range(base_seed, base_seed + sims)
        )
        actual_first = int(first["runs_total"].sum())
        winner = roster.get("winner") or roster.get("eliminator")
        if winner is None:
            outcome = np.nan
        else:
            outcome = 1.0 if winner == team_first else 0.0
        winners = np.array(batch.winner)
        p_first = float(np.mean(winners == plan_first.name) + 0.5 * np.mean(winners == "Tie"))
        totals = batch.first.runs
        if label == "no_era_model":
            from engine import player_projections

            projected = player_projections(batch)
            actual_runs = match.groupby("batter")["runs_batter"].sum()
            actual_wkts = match.groupby("bowler")["_bowler_wicket"].sum()
            actual_six = match[match["runs_batter"] == 6].groupby("batter").size()
            actual_balls = match.groupby("batter")["_ball_faced"].sum()
            for inn in (batch.first, batch.second):
                for k, name in enumerate(inn.order):
                    PLAYER_ROWS.append({"match_id": match_id, "player": name, "kind": "six",
                                        "predicted": float(inn.bat_6s[:, k].mean()), "actual": float(actual_six.get(name, 0)),
                                        "pred_balls": float(inn.bat_balls[:, k].mean()), "balls": float(actual_balls.get(name, 0))})
            for row in projected.itertuples(index=False):
                if row.kind == "bat":
                    PLAYER_ROWS.append({"match_id": match_id, "player": row.Player, "kind": "bat",
                                        "predicted": float(row.Runs), "actual": float(actual_runs.get(row.Player, 0))})
                else:
                    PLAYER_ROWS.append({"match_id": match_id, "player": row.Player, "kind": "bowl",
                                        "predicted": float(row.Wickets), "actual": float(actual_wkts.get(row.Player, 0))})
        records.append(
            {
                "variant": label,
                "match_id": match_id,
                "date": str(match["date"].iloc[0].date()),
                "venue": conditions.venue,
                "first": team_first,
                "second": team_second,
                "actual_first": actual_first,
                "pred_mean": float(totals.mean()),
                "pred_p10": float(np.percentile(totals, 10)),
                "pred_p90": float(np.percentile(totals, 90)),
                "pit": float(np.mean(totals < actual_first) + 0.5 * np.mean(totals == actual_first)),
                "pred_wkts": float(batch.first.wickets.mean()),
                "actual_wkts": int(first["_wicket"].sum()),
                "pred_fours": float(batch.first.bat_4s.sum(axis=1).mean()),
                "actual_fours": int((first["runs_batter"] == 4).sum()),
                "pred_sixes": float(batch.first.bat_6s.sum(axis=1).mean()),
                "actual_sixes": int((first["runs_batter"] == 6).sum()),
                "pred_second": float(batch.second.runs.mean()),
                "actual_second": int(second["runs_total"].sum()),
                "crps": crps(totals, actual_first),
                **{f"p_ge_{t}": float(np.mean(totals >= t)) for t in (220, 240, 260, 280, 300)},
                "p_first": p_first,
                "first_won": outcome,
            }
        )
        print(label, match_id, records[-1]["actual_first"], round(records[-1]["pred_mean"], 1), round(p_first, 2), outcome, flush=True)
    return pd.DataFrame(records)


def summarise(table: pd.DataFrame) -> dict:
    settled = table.dropna(subset=["first_won"])
    p = settled["p_first"].clip(0.01, 0.99)
    y = settled["first_won"]
    return {
        "matches": int(len(table)),
        "mean_actual_first": float(table["actual_first"].mean()),
        "mean_predicted_first": float(table["pred_mean"].mean()),
        "bias_first": float((table["pred_mean"] - table["actual_first"]).mean()),
        "mae_first": float((table["pred_mean"] - table["actual_first"]).abs().mean()),
        "coverage_80": float(((table["actual_first"] >= table["pred_p10"]) & (table["actual_first"] <= table["pred_p90"])).mean()),
        "crps_first": float(table["crps"].mean()),
        "win_brier": float(np.mean((p - y) ** 2)),
        "win_log_loss": float(log_loss(y, p, labels=[0, 1])),
        "win_accuracy": float(np.mean((p > 0.5) == (y == 1))),
        "first_innings_shape": {
            key: {"predicted": float(table[f"pred_{key}"].mean()), "actual": float(table[f"actual_{key}"].mean())}
            for key in ("wkts", "fours", "sixes")
        },
        "settled_matches": int(len(settled)),
        "extremes": {
            str(t): {"expected": round(float(table[f"p_ge_{t}"].sum()), 2), "actual": int((table["actual_first"] >= t).sum())}
            for t in (220, 240, 260, 280, 300) if f"p_ge_{t}" in table
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "Data" / "ipl_cricsheet.csv")
    parser.add_argument("--zip", type=Path, required=True, help="Cricsheet ipl_json.zip")
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--full", type=Path, default=ROOT / "work" / "holdout_full")
    parser.add_argument("--noera", type=Path, default=ROOT / "work" / "holdout_noera")
    parser.add_argument("--model", default="calibrated_blend")
    parser.add_argument("--full-strengths", type=Path, default=None)
    parser.add_argument("--noera-strengths", type=Path, default=None)
    parser.add_argument("--sims", type=int, default=200)
    parser.add_argument("--skip-full", action="store_true", help="Only evaluate the shipped variant.")
    parser.add_argument("--note", default="", help="Short note stored with the results.")
    parser.add_argument("--sim-calibration", type=Path, default=None, help="JSON of outcome multipliers.")
    parser.add_argument("--venue-effects", type=Path, default=None, help="JSON from venue_effects.py")
    parser.add_argument("--hindsight-bowlers", action="store_true", help="Use the bowlers who actually bowled.")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "evaluation")
    args = parser.parse_args()

    global PRE_MATCH, SIM_CALIBRATION
    PRE_MATCH = not args.hindsight_bowlers
    if args.sim_calibration:
        SIM_CALIBRATION = json.loads(args.sim_calibration.read_text())
    raw = pd.read_csv(args.data, low_memory=False)
    frame = prepare_deliveries(raw)
    holdout = frame[frame["date"].dt.year == args.season].copy()
    print(f"Holdout: {len(holdout):,} deliveries, {holdout['match_id'].nunique()} matches", flush=True)
    rosters = match_rosters(args.zip, args.season)

    from tune_layers import reference_rpo

    reference = reference_rpo(frame, pd.Timestamp(f"{args.season}-01-01"))
    full_file = json.loads(args.full_strengths.read_text()) if args.full_strengths else {}
    noera_file = json.loads(args.noera_strengths.read_text()) if args.noera_strengths else {}
    full_strengths, full_bias = full_file.get("strengths", {}), full_file.get("class_bias", {})
    noera_strengths, noera_bias = noera_file.get("strengths", {}), noera_file.get("class_bias", {})

    full_meta, _, full_models = load_artifacts("modern", root=args.full)
    noera_meta, _, noera_models = load_artifacts("modern", root=args.noera)
    full_meta = add_season_tables(apply_strengths(full_meta, full_strengths, reference, full_bias), frame, args.season)
    noera_meta = add_season_tables(apply_strengths(noera_meta, noera_strengths, reference, noera_bias), frame, args.season)
    if args.venue_effects:
        effects = json.loads(args.venue_effects.read_text())["effects"]
        full_meta["venue_effects"] = effects
        noera_meta["venue_effects"] = effects
    era_now = default_era(full_meta, args.season)
    era_old = default_era(full_meta, 2022)

    balls = []
    if not args.skip_full:
        balls, _ = ball_level(holdout, args.full, frame, args.season, full_strengths, "full", full_bias)
    noera_balls, _ = ball_level(holdout, args.noera, frame, args.season, noera_strengths, "no_era_model", noera_bias)
    balls += noera_balls

    tables = [] if args.skip_full else [
        match_level(holdout, rosters, full_models, full_meta, args.model, era_now, args.sims, "full"),
        match_level(holdout, rosters, full_models, full_meta, args.model, era_old, args.sims, "era_blind"),
    ]
    tables += [
        match_level(holdout, rosters, noera_models, noera_meta, args.model, era_now, args.sims, "no_era_model"),
    ]
    matches = pd.concat(tables, ignore_index=True)
    summary = {label: summarise(group) for label, group in matches.groupby("variant")}
    settled = matches[matches["variant"] == "no_era_model"].dropna(subset=["first_won"])
    summary["baselines"] = {
        "coin_flip_brier": 0.25,
        "batting_first_rate": float(settled["first_won"].mean()),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    payload = {
        "season": args.season,
        "trained_through": full_meta.get("data_end_date"),
        "deliveries": int(len(holdout)),
        "sims_per_match": args.sims,
        "model": args.model,
        "era": {"full": era_now, "era_blind": era_old},
        "ball_level": balls,
        "match_level": summary,
        "win_model": full_meta.get("win_model_report", {}),
        "strengths": {"full": full_strengths, "no_era_model": noera_strengths},
        "note": args.note,
    }
    (args.out / f"holdout_{args.season}.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    matches.to_csv(args.out / f"holdout_{args.season}_matches.csv", index=False)
    if PLAYER_ROWS:
        players = pd.DataFrame(PLAYER_ROWS)
        season = players.groupby(["player", "kind"]).agg(
            matches=("match_id", "nunique"), predicted=("predicted", "sum"), actual=("actual", "sum")
        ).reset_index()
        season.to_csv(args.out / f"holdout_{args.season}_players.csv", index=False)
        summary_players = {}
        for kind, group in season[season["matches"] >= 5].groupby("kind"):
            summary_players[kind] = {
                "players": int(len(group)),
                "correlation": float(np.corrcoef(group["predicted"], group["actual"])[0, 1]),
                "mae_per_match": float(((group["predicted"] - group["actual"]).abs() / group["matches"]).mean()),
                "total_predicted": float(group["predicted"].sum()),
                "total_actual": float(group["actual"].sum()),
            }
        payload["players"] = summary_players
        (args.out / f"holdout_{args.season}.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
        print(json.dumps(summary_players, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
