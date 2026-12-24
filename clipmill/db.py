"""Tiny SQLite layer. JSON columns are stored as text and decoded on read."""
from __future__ import annotations

import json
import sqlite3
import threading

from .config import DATA, now

DB_PATH = DATA / "clipmill.sqlite"
JSON_COLS = {"options", "hashtags", "words", "style", "framing", "data"}

_lock = threading.RLock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute("PRAGMA foreign_keys=ON")

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
  id TEXT PRIMARY KEY, name TEXT, source_url TEXT, source_path TEXT,
  status TEXT, stage TEXT, progress REAL DEFAULT 0, error TEXT,
  duration REAL, width INTEGER, height INTEGER, fps REAL, language TEXT,
  options TEXT, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS clips(
  id TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  idx INTEGER, start REAL, "end" REAL, title TEXT, hook TEXT, caption TEXT,
  hashtags TEXT, score REAL, reason TEXT, words TEXT, style TEXT, template_id TEXT,
  framing TEXT, status TEXT, error TEXT, output TEXT, thumb TEXT,
  preview TEXT, preview_start REAL, preview_end REAL, progress REAL DEFAULT 0,
  rendered_at REAL, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, ref TEXT, status TEXT,
  progress REAL DEFAULT 0, message TEXT, error TEXT,
  created_at REAL, started_at REAL, finished_at REAL);
CREATE TABLE IF NOT EXISTS posts(
  id TEXT PRIMARY KEY, clip_id TEXT REFERENCES clips(id) ON DELETE CASCADE,
  platform TEXT, status TEXT, scheduled_at REAL, title TEXT, description TEXT,
  options TEXT, remote_id TEXT, url TEXT, error TEXT, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS templates(
  id TEXT PRIMARY KEY, name TEXT, data TEXT, builtin INTEGER DEFAULT 0, updated_at REAL);
CREATE TABLE IF NOT EXISTS seen_files(
  path TEXT PRIMARY KEY, size INTEGER, mtime REAL, project_id TEXT, created_at REAL);
CREATE INDEX IF NOT EXISTS clips_project ON clips(project_id);
CREATE INDEX IF NOT EXISTS posts_status ON posts(status, scheduled_at);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status, id);
"""

with _lock:
    _conn.executescript(SCHEMA)


def _decode(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for k in JSON_COLS & d.keys():
        if isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except json.JSONDecodeError:
                pass
    return d


def _encode(values: dict) -> dict:
    out = {}
    for k, v in values.items():
        out[k] = json.dumps(v) if k in JSON_COLS and not isinstance(v, str) and v is not None else v
    return out


def q(sql: str, args: tuple | list = ()) -> list[dict]:
    with _lock:
        return [_decode(r) for r in _conn.execute(sql, args).fetchall()]


def one(sql: str, args: tuple | list = ()) -> dict | None:
    with _lock:
        return _decode(_conn.execute(sql, args).fetchone())


def execute(sql: str, args: tuple | list = ()) -> int:
    with _lock:
        cur = _conn.execute(sql, args)
        return cur.lastrowid


def insert(table: str, values: dict) -> None:
    values = _encode(values)
    cols = ",".join(f'"{c}"' for c in values)
    marks = ",".join("?" for _ in values)
    with _lock:
        _conn.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", list(values.values()))


def update(table: str, key: str, values: dict) -> None:
    if not values:
        return
    values = dict(values)
    if table in ("projects", "clips", "posts"):
        values.setdefault("updated_at", now())
    values = _encode(values)
    sets = ",".join(f'"{c}"=?' for c in values)
    with _lock:
        _conn.execute(f"UPDATE {table} SET {sets} WHERE id=?", [*values.values(), key])


def get(table: str, key: str) -> dict | None:
    return one(f"SELECT * FROM {table} WHERE id=?", (key,))


def delete(table: str, key: str) -> None:
    with _lock:
        _conn.execute(f"DELETE FROM {table} WHERE id=?", (key,))
