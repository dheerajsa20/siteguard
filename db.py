"""SQLite logging (owner: Yashwanth).

STARTER VERSION: enough for main.py and the dashboard to work.
Yashwanth: extend it (get_recent, counts_today, tests) but keep these names and the table.
"""
import os
import sqlite3
import threading

import config

_lock = threading.Lock()
_conn = None

SCHEMA = """CREATE TABLE IF NOT EXISTS violations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, camera TEXT, track_id INTEGER, type TEXT, snapshot TEXT)"""


def _connect():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
        _conn.execute(SCHEMA)
        _conn.commit()
    return _conn


def init_db():
    os.makedirs(config.SNAP_DIR, exist_ok=True)
    with _lock:
        _connect()


def log_violation(ts, camera, track_id, vtype, snapshot_path):
    """Contract: insert one violation row. Never raises."""
    try:
        with _lock:
            c = _connect()
            c.execute("INSERT INTO violations (ts, camera, track_id, type, snapshot) VALUES (?, ?, ?, ?, ?)",
                      (ts, camera, track_id, vtype, snapshot_path))
            c.commit()
    except Exception as e:  # noqa: BLE001
        print(f"[db] could not log violation: {e}")


def get_recent(n=50):
    with _lock:
        rows = _connect().execute(
            "SELECT id, ts, camera, track_id, type, snapshot FROM violations ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    keys = ("id", "ts", "camera", "track_id", "type", "snapshot")
    return [dict(zip(keys, r)) for r in rows]


if __name__ == "__main__":
    init_db()
    log_violation("2026-12-01 10:00:00", "cam1", 7, "no_helmet", "snapshots/test.jpg")
    print(get_recent(5))
