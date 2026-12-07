"""Infer bowling kind for players without a recorded style.

Cricsheet has no bowling styles, and the Kaggle table covers IPL players only.
A bowler's record carries a signature, though: spinners take stumpings and bowl
the middle overs, pacers bowl more wides and no-balls and the death overs. A
classifier trained on the IPL bowlers whose styles are known predicts a kind for
everyone else in the world index; low-confidence predictions fall back to the
coarse pace/spin call.

    python infer_styles.py --data Data/world_dataset.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import cross_val_predict

from data_pipeline import PACE_KINDS, phase_from_over

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "artifacts" / "world" / "inferred_kinds.csv"


def bowler_features(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    kind = frame["wicket_kind"].fillna("").astype(str).str.lower()
    extra = frame["extra_type"].fillna("").astype(str)
    frame["phase"] = frame["over"].astype(int).map(phase_from_over)
    frame["key"] = frame["bowler_id"].fillna("").astype(str).where(
        frame["bowler_id"].fillna("").astype(str).ne(""), "name:" + frame["bowler"].astype(str)
    )
    flags = pd.DataFrame({
        "key": frame["key"],
        "name": frame["bowler"],
        "legal": frame["valid_ball"],
        "runs": frame["runs_bowler"],
        "wide": extra.eq("wides").astype(int),
        "noball": extra.eq("noballs").astype(int),
        "bye": extra.isin(["byes", "legbyes"]).astype(int),
        "dot": ((frame["runs_total"] == 0) & frame["valid_ball"].eq(1)).astype(int),
        "four": (frame["runs_batter"] == 4).astype(int),
        "six": (frame["runs_batter"] == 6).astype(int),
        "stumped": kind.eq("stumped").astype(int),
        "lbw": kind.eq("lbw").astype(int),
        "bowled": kind.eq("bowled").astype(int),
        "caught": kind.isin(["caught", "caught and bowled"]).astype(int),
        "caught_behind": 0,
        "pp": frame["phase"].eq("powerplay").astype(int) * frame["valid_ball"],
        "death": frame["phase"].eq("death").astype(int) * frame["valid_ball"],
        "over1": frame["over"].astype(int).eq(0).astype(int) * frame["valid_ball"],
    })
    agg = flags.groupby("key").agg({**{c: "sum" for c in flags.columns if c not in {"key", "name"}}, "name": "last"})
    balls = agg["legal"].clip(lower=1)
    wickets = (agg["stumped"] + agg["lbw"] + agg["bowled"] + agg["caught"]).clip(lower=1)
    features = pd.DataFrame({
        "economy": 6 * agg["runs"] / balls,
        "wide_rate": agg["wide"] / balls,
        "noball_rate": agg["noball"] / balls,
        "bye_rate": agg["bye"] / balls,
        "dot_rate": agg["dot"] / balls,
        "four_rate": agg["four"] / balls,
        "six_rate": agg["six"] / balls,
        "stumped_share": agg["stumped"] / wickets,
        "lbw_share": agg["lbw"] / wickets,
        "bowled_share": agg["bowled"] / wickets,
        "pp_share": agg["pp"] / balls,
        "death_share": agg["death"] / balls,
        "first_over_share": agg["over1"] / balls,
        "balls": agg["legal"],
    })
    features["name"] = agg["name"]
    return features


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "Data" / "world_dataset.csv")
    parser.add_argument("--styles", type=Path, default=ROOT / "Data" / "player_styles.csv")
    parser.add_argument("--min-balls", type=int, default=120)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    columns = ["bowler", "bowler_id", "over", "valid_ball", "runs_bowler", "runs_total", "runs_batter",
               "extra_type", "wicket_kind"]
    features = bowler_features(pd.read_csv(args.data, usecols=columns, low_memory=False))
    features = features[features["balls"] >= args.min_balls]
    styles = pd.read_csv(args.styles).set_index("player")["bowling_kind"]
    labelled = features[features["name"].map(styles).fillna("unknown").ne("unknown")].copy()
    labelled["kind"] = labelled["name"].map(styles)
    X_cols = [c for c in features.columns if c not in {"name", "balls"}]

    model = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, random_state=7)
    cv = cross_val_predict(model, labelled[X_cols], labelled["kind"], cv=5, method="predict_proba")
    classes = np.array(sorted(labelled["kind"].unique()))
    predicted = classes[cv.argmax(axis=1)]
    coarse = lambda k: "pace" if k in PACE_KINDS else "spin"
    exact = float((predicted == labelled["kind"]).mean())
    coarse_acc = float((pd.Series(predicted).map(coarse).values == labelled["kind"].map(coarse).values).mean())
    confident = cv.max(axis=1) >= 0.6
    confident_acc = float((predicted[confident] == labelled["kind"].values[confident]).mean())
    print(f"{len(labelled)} labelled bowlers · 5-fold exact {exact:.3f} · pace/spin {coarse_acc:.3f} · "
          f"confident ({confident.mean():.0%}) exact {confident_acc:.3f}")

    model.fit(labelled[X_cols], labelled["kind"])
    unknown = features[features["name"].map(styles).fillna("unknown").eq("unknown")].copy()
    probabilities = model.predict_proba(unknown[X_cols])
    best = probabilities.argmax(axis=1)
    model_classes = np.asarray(model.classes_)
    kinds = model_classes[best]
    pace_prob = probabilities[:, [i for i, c in enumerate(model_classes) if c in PACE_KINDS]].sum(axis=1)
    fallback = np.where(pace_prob >= 0.5, "right_pace", "off_spin")
    confidence = probabilities.max(axis=1)
    unknown["kind"] = np.where(confidence >= 0.6, kinds, fallback)
    unknown["confidence"] = np.round(np.where(confidence >= 0.6, confidence, np.maximum(pace_prob, 1 - pace_prob)), 3)
    out = unknown.reset_index()[["key", "name", "kind", "confidence"]]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.out, index=False)
    print(f"Inferred {len(out):,} bowlers -> {args.out}")
    print(out["kind"].value_counts().to_string())


if __name__ == "__main__":
    main()
