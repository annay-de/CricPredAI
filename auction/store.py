"""Persistence: rooms, their permanent event log and match results.

Postgres when DATABASE_URL is set (Neon in production), SQLite otherwise.
Each save writes the room snapshot, its new events and new matches in one
transaction, so a sale and the purse it moves are never half-stored.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS rooms (code TEXT PRIMARY KEY, status TEXT NOT NULL, data TEXT NOT NULL, updated_at DOUBLE PRECISION NOT NULL)",
    "CREATE TABLE IF NOT EXISTS events (room TEXT NOT NULL, seq INTEGER NOT NULL, at DOUBLE PRECISION NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (room, seq))",
    "CREATE TABLE IF NOT EXISTS matches (room TEXT NOT NULL, match_id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (room, match_id))",
]


class Store:
    def __init__(self, url: Optional[str] = None):
        self.url = url or os.environ.get("DATABASE_URL") or ""
        self.lock = threading.Lock()
        if self.url.startswith("postgres"):
            import psycopg

            self.kind = "postgres"
            self.conn = psycopg.connect(self.url, autocommit=False)
            self.mark = "%s"
        else:
            self.kind = "sqlite"
            path = self.url.removeprefix("sqlite:///") or str(Path(os.environ.get("AUCTION_DATA", ".")) / "auction.db")
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(path, check_same_thread=False)
            self.mark = "?"
        with self.lock:
            cur = self.conn.cursor()
            for statement in SCHEMA:
                cur.execute(statement)
            self.conn.commit()

    def _sql(self, text: str) -> str:
        return text.replace("?", self.mark)

    def _reconnect(self):
        if self.kind == "postgres":
            import psycopg

            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = psycopg.connect(self.url, autocommit=False)

    def save(self, code: str, status: str, snapshot, events: list[dict], matches: dict) -> None:
        """`snapshot` is the room as a dict or as JSON text already."""
        text = snapshot if isinstance(snapshot, str) else json.dumps(snapshot)
        for attempt in range(2):
            try:
                with self.lock:
                    cur = self.conn.cursor()
                    upsert = ("INSERT INTO rooms (code, status, data, updated_at) VALUES (?, ?, ?, ?) "
                              "ON CONFLICT (code) DO UPDATE SET status = excluded.status, data = excluded.data, "
                              "updated_at = excluded.updated_at")
                    cur.execute(self._sql(upsert), (code, status, text, time.time()))
                    for e in events:
                        cur.execute(self._sql("INSERT INTO events (room, seq, at, kind, data) VALUES (?, ?, ?, ?, ?) "
                                              "ON CONFLICT (room, seq) DO NOTHING"),
                                    (code, e["seq"], e["at"], e["kind"], json.dumps(e)))
                    for match_id, data in matches.items():
                        cur.execute(self._sql("INSERT INTO matches (room, match_id, data) VALUES (?, ?, ?) "
                                              "ON CONFLICT (room, match_id) DO UPDATE SET data = excluded.data"),
                                    (code, match_id, json.dumps(data)))
                    self.conn.commit()
                return
            except Exception:
                with self.lock:
                    try:
                        self.conn.rollback()
                    except Exception:
                        pass
                    if attempt == 0:
                        self._reconnect()
                if attempt == 1:
                    raise

    def _read(self, sql: str, args: tuple) -> list:
        """Run a query, reconnecting once if the database dropped the
        connection (Neon's free tier sleeps when idle)."""
        for attempt in range(2):
            try:
                with self.lock:
                    cur = self.conn.cursor()
                    cur.execute(self._sql(sql), args)
                    rows = cur.fetchall()
                    if self.kind == "postgres":
                        self.conn.commit()
                return rows
            except Exception:
                with self.lock:
                    try:
                        self.conn.rollback()
                    except Exception:
                        pass
                    if attempt == 0 and self.kind == "postgres":
                        self._reconnect()
                        continue
                raise
        return []

    def delete(self, code: str) -> bool:
        """Remove a room, its events and its matches. True if it existed."""
        for attempt in range(2):
            try:
                with self.lock:
                    cur = self.conn.cursor()
                    cur.execute(self._sql("DELETE FROM rooms WHERE code = ?"), (code,))
                    existed = cur.rowcount > 0
                    cur.execute(self._sql("DELETE FROM events WHERE room = ?"), (code,))
                    cur.execute(self._sql("DELETE FROM matches WHERE room = ?"), (code,))
                    self.conn.commit()
                return existed
            except Exception:
                with self.lock:
                    try:
                        self.conn.rollback()
                    except Exception:
                        pass
                    if attempt == 0 and self.kind == "postgres":
                        self._reconnect()
                        continue
                raise
        return False

    def rooms(self, since: float = 0.0) -> list[dict]:
        rows = self._read("SELECT data FROM rooms WHERE updated_at >= ?", (since,))
        return [json.loads(r[0]) for r in rows]

    def room(self, code: str) -> Optional[dict]:
        rows = self._read("SELECT data FROM rooms WHERE code = ?", (code,))
        return json.loads(rows[0][0]) if rows else None

    def events(self, code: str) -> list[dict]:
        rows = self._read("SELECT data FROM events WHERE room = ? ORDER BY seq", (code,))
        return [json.loads(r[0]) for r in rows]

    def matches(self, code: str) -> dict:
        rows = self._read("SELECT match_id, data FROM matches WHERE room = ?", (code,))
        return {r[0]: json.loads(r[1]) for r in rows}
