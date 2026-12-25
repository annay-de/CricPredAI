"""Players' common full names (Sunil Narine for SP Narine), for display and
search. The model and every table keep Cricsheet's names; this only labels
them. Built by context_data.py --only names into Data/player_names.csv."""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).resolve().parent / "Data" / "player_names.csv"


@lru_cache(maxsize=1)
def full_names() -> dict[str, str]:
    """Cricsheet name -> full name, only where they differ."""
    if not PATH.exists():
        return {}
    out: dict[str, str] = {}
    with PATH.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            name, full = row["name"], row["full_name"]
            if full and full != name:
                out.setdefault(name, full)
    return out


def full_name(name: str) -> str:
    return full_names().get(name, name)
