"""Artifacts and match conditions for each player pool.

- "mini2027": the official 2027 mini-auction list, on the modern profile at
  next season's scoring level (auction/pool_2027.py).

- "next": the modern profile, next season's scoring level, Impact Player on.
- "legends": the all-time profile with every player at their peak (legends.py)
  and the all-era average scoring level, as the Lab's Legends era.
"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import Conditions  # noqa: E402
from simulator import default_era, load_artifacts, shared_artifacts  # noqa: E402

POOLS = {"next": "modern", "legends": "lifetime", "mini2027": "modern"}
POOL_LABELS = {"next": "Next season", "legends": "Legends", "mini2027": "2027 mini auction"}
MODEL_NAME = "xgboost"


@lru_cache(maxsize=2)
def artifacts(pool: str):
    """(meta, models) for a pool, loaded once per process. AUCTION_ARTIFACTS_ROOT
    points at another artifacts folder (value_check.py uses a cutoff model)."""
    root = os.environ.get("AUCTION_ARTIFACTS_ROOT")
    if root:
        meta, _report, models = load_artifacts(POOLS[pool], root=Path(root))
    else:  # the same loaded copy the Lab uses
        meta, _report, models = shared_artifacts(POOLS[pool])
    return meta, models


def era(pool: str) -> dict:
    meta, _ = artifacts(pool)
    if pool == "legends":
        environment = meta.get("season_environment", {})
        rpo = float(np.mean([v["rpo"] for v in environment.values()]))
        return {"impact_era": 1, "env_rpo": rpo, "legends": True}
    settings = default_era(meta)
    return {**settings, "legends": False}


def conditions(pool: str, venue: str, toss_winner: str, toss_decision: str, impact_rule: bool = True) -> Conditions:
    settings = era(pool)
    return Conditions(
        venue=venue,
        toss_winner=toss_winner,
        toss_decision=toss_decision,
        impact_rule=impact_rule,
        impact_era=int(settings["impact_era"]),
        env_rpo=float(settings["env_rpo"]),
        legends=bool(settings["legends"]),
    )
