"""Page blocks: the server lays out results and model pages as a list of
plain blocks, and the browser draws them. Keeps every number and label
in Python, so the web site shows exactly what the Streamlit Lab showed."""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go


def cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (bool, np.bool_)):
        return "True" if value else "False"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        value = float(value)
        if math.isnan(value):
            return ""
        if value.is_integer() and abs(value) < 1e15:
            return f"{value:.1f}"
        return f"{round(value, 4):g}" if abs(value) < 1 else f"{round(value, 2):g}"
    return str(value)


def table(frame: pd.DataFrame) -> dict:
    return {
        "type": "table",
        "columns": [str(c) for c in frame.columns],
        "rows": [[cell(v) for v in row] for row in frame.itertuples(index=False, name=None)],
    }


def figure(fig: go.Figure) -> dict:
    return {"type": "figure", "spec": json.loads(fig.to_json())}


def section(title: str, eyebrow: str = "") -> dict:
    """A heading; words between asterisks are set in serif italic."""
    return {"type": "section", "title": title, "eyebrow": eyebrow}


def h4(text: str) -> dict:
    return {"type": "h4", "text": text}


def caption(text: str) -> dict:
    return {"type": "caption", "text": text}


def columns(*cols: list[dict]) -> dict:
    return {"type": "columns", "columns": list(cols)}


def metrics(items: list[tuple[str, str]]) -> dict:
    return {"type": "metrics", "items": [{"label": k, "value": v} for k, v in items]}
