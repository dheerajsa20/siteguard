"""SQLite logging (owner: Yashwanth).

Table (shared contract, do not change):
  violations(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, camera TEXT,
             track_id INTEGER, type TEXT, snapshot TEXT)
  ts is 'YYYY-MM-DD HH:MM:SS'.

All functions are thread-safe (one lock around one shared connection) and
never raise: on an error they print it and return an empty/default value,
so a database problem can never stop the video loop.
"""
import os
import sqlite3
import threading
from datetime import date as _date, timedelta

import config

TYPES = ("no_helmet", "no_vest", "zone", "fall")

_lock = threading.Lock()
_conn = None

SCHEMA = """CREATE TABLE IF NOT EXISTS violations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT, camera TEXT, track_id INTEGER, type TEXT, snapshot TEXT)"""


def _connect():
    """Open the shared connection the first time. Call only while holding _lock."""
    global _conn
    if _conn is None:
        folder = os.path.dirname(config.DB_PATH)
        if folder:
            os.makedirs(folder, exist_ok=True)
        _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=5)
        # WAL lets the dashboard read while main.py is writing, without "database is locked"
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute(SCHEMA)
        _conn.commit()
    return _conn


def _day(d):
    """Accept a date, a datetime or a 'YYYY-MM-DD' string; return 'YYYY-MM-DD'."""
    if d is None:
        return _date.today().isoformat()
    if hasattr(d, "isoformat"):
        return d.isoformat()[:10]
    return str(d)[:10]


def init_db():
    """Create the snapshot folder and the table. Never raises."""
    try:
        os.makedirs(config.SNAP_DIR, exist_ok=True)
        with _lock:
            _connect()
    except Exception as e:  # noqa: BLE001
        print(f"[db] could not open database {config.DB_PATH}: {e}")


def close():
    """Close the shared connection (the next call opens it again, e.g. after DB_PATH changed)."""
    global _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:  # noqa: BLE001
                pass
            _conn = None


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
    """The newest n rows as a list of dicts (newest first)."""
    keys = ("id", "ts", "camera", "track_id", "type", "snapshot")
    try:
        with _lock:
            rows = _connect().execute(
                "SELECT id, ts, camera, track_id, type, snapshot FROM violations ORDER BY id DESC LIMIT ?",
                (n,)).fetchall()
        return [dict(zip(keys, r)) for r in rows]
    except Exception as e:  # noqa: BLE001
        print(f"[db] could not read recent violations: {e}")
        return []


def counts_for_date(day, camera=None):
    """{'no_helmet': n, 'no_vest': n, 'zone': n, 'fall': n} for one day.
    day: a date or 'YYYY-MM-DD'. camera: only this camera, or None for all."""
    counts = {t: 0 for t in TYPES}
    sql = "SELECT type, COUNT(*) FROM violations WHERE substr(ts, 1, 10) = ?"
    args = [_day(day)]
    if camera:
        sql += " AND camera = ?"
        args.append(camera)
    sql += " GROUP BY type"
    try:
        with _lock:
            rows = _connect().execute(sql, args).fetchall()
        for vtype, n in rows:
            counts[vtype] = n
    except Exception as e:  # noqa: BLE001
        print(f"[db] could not count violations: {e}")
    return counts


def counts_today(camera=None):
    """counts_for_date() for today."""
    return counts_for_date(_date.today(), camera)


def score_from_counts(counts):
    """100 minus the penalty of every violation (config.SCORE_PENALTY), never below 0."""
    penalty = sum(config.SCORE_PENALTY.get(t, 0) * n for t, n in counts.items())
    return max(0, 100 - penalty)


def safety_score(day, camera=None):
    """Daily safety score 0-100 for one day (see score_from_counts)."""
    return score_from_counts(counts_for_date(day, camera))


def clear_all():
    """Delete every violation row. Returns how many rows were deleted (0 on error).
    Snapshot image files are NOT deleted."""
    try:
        with _lock:
            c = _connect()
            n = c.execute("DELETE FROM violations").rowcount
            c.commit()
        return n
    except Exception as e:  # noqa: BLE001
        print(f"[db] could not clear the database: {e}")
        return 0


if __name__ == "__main__":
    # Self-test on a temporary database, so the real siteguard.db is not touched.
    import tempfile
    from datetime import datetime

    config.DB_PATH = os.path.join(tempfile.mkdtemp(), "selftest.db")
    config.SNAP_DIR = os.path.dirname(config.DB_PATH)
    init_db()
    now = datetime.now()
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    log_violation(now.strftime("%Y-%m-%d %H:%M:%S"), "cam1", 7, "no_helmet", "snapshots/a.jpg")
    log_violation(now.strftime("%Y-%m-%d %H:%M:%S"), "cam1", 8, "zone", "snapshots/b.jpg")
    log_violation(yesterday, "cam2", 9, "fall", "snapshots/c.jpg")
    print("recent:", get_recent(5))
    print("today:", counts_today(), " score:", safety_score(now.date()))
    print("yesterday:", counts_for_date(now.date() - timedelta(days=1)),
          " score:", safety_score(now.date() - timedelta(days=1)))
    print("cleared rows:", clear_all())
    close()
    print("db self-test OK, temporary database:", config.DB_PATH)
