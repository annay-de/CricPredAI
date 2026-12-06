"""Build Data/player_styles.csv: batting hand and bowling kind per player.

Source: the Kaggle IPL dataset (maratheabhishek/ipl-dataset-2008-to-2025),
which tags every player and every delivery with a batting and bowling style.
Names in that dataset follow Cricsheet's naming, so the table joins directly
onto Cricsheet deliveries.

    python Data/build_player_styles.py --kaggle-dir Data/ipl_dataset
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "Data" / "player_styles.csv"

# Players missing from the Kaggle tables, filled by hand.
MANUAL = {
    "BJ Dwarshuis": ("left", "Left arm Fast medium"),
}


def bowling_kind(style: object) -> str:
    """Collapse a free-text bowling style into one of six kinds."""
    text = str(style or "").strip()
    if not text or text.lower() == "nan":
        return "unknown"
    first = text.split(",")[0].strip().lower()
    if "offbreak" in first or "off break" in first:
        return "off_spin"
    if "legbreak" in first or "wrist" in first or "googly" in first:
        return "wrist_spin"
    if "orthodox" in first:
        return "left_spin"
    if first.startswith("left arm") and ("fast" in first or "medium" in first):
        return "left_pace"
    if first.startswith("right arm") and ("fast" in first or "medium" in first):
        return "right_pace"
    return "unknown"


def batting_hand(style: object) -> str:
    text = str(style or "").lower()
    if text.startswith("left"):
        return "left"
    if text.startswith("right"):
        return "right"
    return "unknown"


def build(kaggle_dir: Path) -> pd.DataFrame:
    players = pd.read_csv(kaggle_dir / "players-data-updated.csv")
    balls = pd.read_csv(
        kaggle_dir / "ball_by_ball_data.csv",
        usecols=["batter", "bowler", "batsman_type", "bowler_type"],
    )
    hand = (
        balls.dropna(subset=["batsman_type"])
        .groupby("batter")["batsman_type"]
        .agg(lambda s: s.mode().iat[0])
    )
    bowl = (
        balls.dropna(subset=["bowler_type"])
        .groupby("bowler")["bowler_type"]
        .agg(lambda s: s.mode().iat[0])
    )
    rows: dict[str, dict] = {}
    for record in players.itertuples(index=False):
        rows[str(record.player_name).strip()] = {
            "bat_style": record.bat_style,
            "bowl_style": record.bowl_style,
        }
    for name, style in hand.items():
        rows.setdefault(str(name), {}).setdefault("bat_style", style)
    for name, style in bowl.items():
        entry = rows.setdefault(str(name), {})
        if not str(entry.get("bowl_style") or "").strip() or str(entry.get("bowl_style")) == "nan":
            entry["bowl_style"] = style
    for name, (hand_value, style) in MANUAL.items():
        rows[name] = {"bat_style": f"{hand_value.title()} hand Bat", "bowl_style": style}

    frame = pd.DataFrame(
        [
            {
                "player": name,
                "batting_hand": batting_hand(entry.get("bat_style")),
                "bowling_kind": bowling_kind(entry.get("bowl_style")),
                "bowling_style": str(entry.get("bowl_style") or "").strip().replace("nan", ""),
            }
            for name, entry in rows.items()
        ]
    ).sort_values("player")
    return frame


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kaggle-dir", type=Path, default=ROOT / "Data" / "ipl_dataset")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    frame = build(args.kaggle_dir)
    frame.to_csv(args.output, index=False)
    print(f"Wrote {len(frame)} players to {args.output}")
    print(frame["bowling_kind"].value_counts().to_string())


if __name__ == "__main__":
    main()
