"""Database and file access for the web console.

The console mostly READS what main.py writes (siteguard.db, snapshots/, the
live frame). The only things it writes are the actions a supervisor takes:
incident status, zones and settings.

Incident status lives in its own table, so the shared `violations` table is
never changed:
    incident_status(violation_id INTEGER PRIMARY KEY, status TEXT, note TEXT, updated_at TEXT)
A violation without a row in incident_status is 'open'.
"""
import json
import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

import config
import db

TYPES = ["no_helmet", "no_vest", "zone", "fall"]
LABELS = {"no_helmet": "Missing helmet", "no_vest": "Missing vest", "zone": "Danger zone", "fall": "Fall"}
SEVERITY = {"zone": "critical", "fall": "critical", "no_helmet": "warning", "no_vest": "warning"}
STATUSES = ["open", "acknowledged", "resolved"]
FAKE_MARK = "fake_"                    # scripts/fake_data.py names its snapshots fake_*.jpg
SORTS = {"ts": "v.ts", "id": "v.id", "type": "v.type", "camera": "v.camera",
         "track_id": "v.track_id", "status": "status"}
CAMERA_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
SNAPSHOT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,200}\.(jpg|jpeg|png)$", re.IGNORECASE)

STATUS_SCHEMA = """CREATE TABLE IF NOT EXISTS incident_status (
  violation_id INTEGER PRIMARY KEY, status TEXT NOT NULL, note TEXT, updated_at TEXT)"""


# ------------------------------------------------------------------ connections
def ensure_schema():
    """Create the tables if they are missing (same violations schema as db.py) and an index on ts.
    Safe to call any time; it never changes existing rows."""
    folder = os.path.dirname(config.DB_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=5)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(db.SCHEMA)
        conn.execute(STATUS_SCHEMA)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_violations_ts ON violations(ts)")
        conn.commit()
    finally:
        conn.close()


def _read(sql, args=()):
    """Run a SELECT on a read-only connection and return the rows as dicts.
    If the tables are missing (database deleted or brand new), create them and try once more."""
    for attempt in (1, 2):
        try:
            if not os.path.exists(config.DB_PATH):
                ensure_schema()
            uri = Path(config.DB_PATH).resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=5)
            conn.row_factory = sqlite3.Row
            try:
                return [dict(r) for r in conn.execute(sql, list(args)).fetchall()]
            finally:
                conn.close()
        except sqlite3.OperationalError as e:
            if attempt == 1 and ("no such table" in str(e) or "locked" in str(e) or "busy" in str(e)):
                if "no such table" in str(e):
                    ensure_schema()
                continue
            raise
    return []


def _write(sql, args=()):
    conn = sqlite3.connect(config.DB_PATH, timeout=5)
    try:
        cur = conn.execute(sql, list(args))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def database_ok():
    try:
        _read("SELECT COUNT(*) AS n FROM violations")
        return True
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------------ small helpers
def parse_day(value):
    """'YYYY-MM-DD' (or None for today) -> date. Raises ValueError for bad input."""
    if not value:
        return date.today()
    return datetime.strptime(value, "%Y-%m-%d").date()


def day_range(day):
    """[start, end) timestamps of one day, as strings comparable with ts."""
    return f"{day:%Y-%m-%d} 00:00:00", f"{day + timedelta(days=1):%Y-%m-%d} 00:00:00"


def snapshot_name(path):
    return os.path.basename(path) if isinstance(path, str) and path else None


def snapshot_file(name):
    """Full path of a snapshot inside SNAP_DIR, or None. Refuses anything that could escape the folder."""
    if not name or not SNAPSHOT_RE.match(name) or name.startswith("latest"):
        return None
    folder = os.path.realpath(config.SNAP_DIR)
    full = os.path.realpath(os.path.join(folder, name))
    if not full.startswith(folder + os.sep) or not os.path.isfile(full):
        return None
    return full


def incident_from_row(r):
    name = snapshot_name(r.get("snapshot"))
    has_file = snapshot_file(name) is not None
    return {
        "id": r["id"], "ts": r["ts"], "camera": r["camera"], "track_id": r["track_id"],
        "type": r["type"], "label": LABELS.get(r["type"], r["type"]),
        "severity": SEVERITY.get(r["type"], "warning"),
        "snapshot": f"/api/snapshots/{name}" if has_file else None,
        "status": r.get("status") or "open", "note": r.get("note") or "",
        "status_updated_at": r.get("updated_at"),
        "fake": bool(name and name.startswith(FAKE_MARK)),
    }


INCIDENT_SELECT = """SELECT v.id, v.ts, v.camera, v.track_id, v.type, v.snapshot,
       COALESCE(s.status, 'open') AS status, s.note, s.updated_at
FROM violations v LEFT JOIN incident_status s ON s.violation_id = v.id"""


def _filters(day=None, date_from=None, date_to=None, types=None, camera=None, statuses=None,
             before=None, q=None):
    """WHERE clause and arguments shared by the list, count and CSV queries."""
    where, args = [], []
    if day:
        start, end = day_range(day)
        where += ["v.ts >= ?", "v.ts < ?"]
        args += [start, end]
    if date_from:
        where.append("v.ts >= ?")
        args.append(day_range(date_from)[0])
    if date_to:
        where.append("v.ts < ?")
        args.append(day_range(date_to)[1])
    if types:
        where.append(f"v.type IN ({','.join('?' * len(types))})")
        args += types
    if camera:
        where.append("v.camera = ?")
        args.append(camera)
    if statuses:
        where.append(f"COALESCE(s.status, 'open') IN ({','.join('?' * len(statuses))})")
        args += statuses
    if before:
        where.append("v.id < ?")
        args.append(int(before))
    if q:
        q = q.strip().lstrip("#")
        if q.isdigit():
            where.append("v.track_id = ?")
            args.append(int(q))
        else:
            where.append("(v.camera LIKE ? OR v.type LIKE ?)")
            args += [f"%{q}%", f"%{q}%"]
    return (" WHERE " + " AND ".join(where)) if where else "", args


# ------------------------------------------------------------------ incidents
def list_incidents(limit=50, offset=0, sort="ts", order="desc", **filters):
    where, args = _filters(**filters)
    col = SORTS.get(sort, "v.ts")
    direction = "ASC" if order == "asc" else "DESC"
    rows = _read(f"{INCIDENT_SELECT}{where} ORDER BY {col} {direction}, v.id {direction} LIMIT ? OFFSET ?",
                 args + [int(limit), int(offset)])
    total = _read(f"SELECT COUNT(*) AS n FROM violations v LEFT JOIN incident_status s "
                  f"ON s.violation_id = v.id{where}", args)[0]["n"]
    items = [incident_from_row(r) for r in rows]
    return {"items": items, "total": total, "limit": int(limit), "offset": int(offset),
            "next_before": items[-1]["id"] if items and sort == "ts" and order == "desc" else None}


def all_incidents(**filters):
    """Every matching incident (for the CSV download), newest first, at most 100 000."""
    where, args = _filters(**filters)
    rows = _read(f"{INCIDENT_SELECT}{where} ORDER BY v.ts DESC, v.id DESC LIMIT 100000", args)
    return [incident_from_row(r) for r in rows]


def get_incident(violation_id):
    rows = _read(f"{INCIDENT_SELECT} WHERE v.id = ?", [int(violation_id)])
    if not rows:
        return None
    item = incident_from_row(rows[0])
    prev = _read("SELECT MAX(id) AS id FROM violations WHERE id < ?", [item["id"]])[0]["id"]
    nxt = _read("SELECT MIN(id) AS id FROM violations WHERE id > ?", [item["id"]])[0]["id"]
    item["prev_id"], item["next_id"] = prev, nxt
    return item


def set_status(violation_id, status, note=""):
    """Save a status for one incident. Returns the updated incident, or None if it does not exist."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if not _read("SELECT id FROM violations WHERE id = ?", [int(violation_id)]):
        return None
    ensure_schema()
    _write("""INSERT INTO incident_status (violation_id, status, note, updated_at) VALUES (?, ?, ?, ?)
              ON CONFLICT(violation_id) DO UPDATE SET status = excluded.status, note = excluded.note,
              updated_at = excluded.updated_at""",
           [int(violation_id), status, (note or "")[:500], datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
    return get_incident(violation_id)


def max_id():
    return _read("SELECT COALESCE(MAX(id), 0) AS n FROM violations")[0]["n"]


def incidents_after(last_id, limit=50):
    rows = _read(f"{INCIDENT_SELECT} WHERE v.id > ? ORDER BY v.id ASC LIMIT ?", [int(last_id), int(limit)])
    return [incident_from_row(r) for r in rows]


def status_mark():
    """Changes whenever any incident status is saved (used by the live events)."""
    r = _read("SELECT COUNT(*) AS n, COALESCE(MAX(updated_at), '') AS t FROM incident_status")[0]
    return f"{r['n']}|{r['t']}"


# ------------------------------------------------------------------ summary and timeline
def hourly_counts(day, camera=None):
    """{type: [24 counts]} for one day."""
    start, end = day_range(day)
    sql = ("SELECT type, CAST(substr(ts, 12, 2) AS INTEGER) AS h, COUNT(*) AS n FROM violations "
           "WHERE ts >= ? AND ts < ?")
    args = [start, end]
    if camera:
        sql += " AND camera = ?"
        args.append(camera)
    series = {t: [0] * 24 for t in TYPES}
    for r in _read(sql + " GROUP BY type, h", args):
        if r["type"] in series and r["h"] is not None and 0 <= r["h"] < 24:
            series[r["type"]][r["h"]] = r["n"]
    return series


def score_band(score):
    if score >= config.SCORE_GOOD:
        return "good"
    return "warn" if score >= config.SCORE_WARN else "bad"


def live_frame_info():
    """(modified time as epoch seconds or None, age in seconds or None)."""
    try:
        mtime = os.path.getmtime(config.LIVE_FRAME)
    except OSError:
        return None, None
    return mtime, max(0.0, datetime.now().timestamp() - mtime)


def detector_info_path():
    """main.py writes what it is playing here (next to the live frame)."""
    return os.path.join(os.path.dirname(config.LIVE_FRAME) or ".", "detector.json")


def detector_info():
    """{'source': 'demo2.mp4', 'camera': 'cam1', ...} from the running main.py, or {}."""
    try:
        with open(detector_info_path(), encoding="utf-8") as f:
            info = json.load(f)
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def summary(day, camera=None):
    prev = day - timedelta(days=1)
    today_h, prev_h = hourly_counts(day, camera), hourly_counts(prev, camera)
    counts = {t: sum(today_h[t]) for t in TYPES}
    counts_prev = {t: sum(prev_h[t]) for t in TYPES}
    score, score_prev = db.score_from_counts(counts), db.score_from_counts(counts_prev)
    total_h = [sum(today_h[t][h] for t in TYPES) for h in range(24)]
    # the score as the day went on (after each hour): used for the score sparkline
    running, score_h = {t: 0 for t in TYPES}, []
    for h in range(24):
        for t in TYPES:
            running[t] += today_h[t][h]
        score_h.append(db.score_from_counts(running))

    start, end = day_range(day)
    cam_sql, cam_args = (" AND v.camera = ?", [camera]) if camera else ("", [])
    open_n = _read("SELECT COUNT(*) AS n FROM violations v LEFT JOIN incident_status s ON s.violation_id = v.id "
                   f"WHERE v.ts >= ? AND v.ts < ? AND COALESCE(s.status, 'open') = 'open'{cam_sql}",
                   [start, end] + cam_args)[0]["n"]
    last = _read(f"SELECT MAX(v.ts) AS ts FROM violations v WHERE 1=1{cam_sql}", cam_args)[0]["ts"]
    # sample rows from scripts/fake_data.py: snapshot files named fake_* ("_" escaped: it is a LIKE wildcard)
    fake = _read("SELECT COUNT(*) AS n FROM violations v WHERE v.ts >= ? AND v.ts < ? AND v.snapshot LIKE ? ESCAPE '\\'"
                 + cam_sql, [day_range(prev)[0], end, "%/" + FAKE_MARK.replace("_", "\\_") + "%"] + cam_args)[0]["n"]
    mtime, age = live_frame_info()
    return {
        "date": day.isoformat(), "camera": camera,
        "score": score, "score_prev": score_prev, "score_delta": score - score_prev, "score_band": score_band(score),
        "counts": counts, "counts_prev": counts_prev,
        "total": sum(counts.values()), "total_prev": sum(counts_prev.values()),
        "open_incidents": open_n,
        "hourly": today_h, "hourly_total": total_h, "hourly_score": score_h,
        "top_risks": top_risks(day, camera, counts, total_h),
        "last_incident_ts": last,
        "last_frame_ts": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S") if mtime else None,
        "fake_data": fake > 0,
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def top_risks(day, camera, counts, total_h):
    """The three facts for the 'top risks' panel (None where there is no data)."""
    start, end = day_range(day)
    most_type = max(TYPES, key=lambda t: counts[t]) if any(counts.values()) else None
    busiest = max(range(24), key=lambda h: total_h[h]) if any(total_h) else None
    cam_sql, cam_args = (" AND camera = ?", [camera]) if camera else ("", [])
    zone_rows = _read("SELECT camera, COUNT(*) AS n FROM violations WHERE type = 'zone' AND ts >= ? AND ts < ?"
                      f"{cam_sql} GROUP BY camera ORDER BY n DESC LIMIT 1", [start, end] + cam_args)
    worker = _read("SELECT track_id, camera, COUNT(*) AS n FROM violations WHERE ts >= ? AND ts < ?"
                   f"{cam_sql} GROUP BY track_id, camera ORDER BY n DESC LIMIT 1", [start, end] + cam_args)
    return {
        "most_frequent": {"type": most_type, "label": LABELS[most_type], "count": counts[most_type]} if most_type else None,
        "busiest_hour": {"hour": busiest, "count": total_h[busiest]} if busiest is not None else None,
        "zone_camera": {"camera": zone_rows[0]["camera"], "count": zone_rows[0]["n"]} if zone_rows else None,
        "repeat_worker": ({"track_id": worker[0]["track_id"], "camera": worker[0]["camera"], "count": worker[0]["n"]}
                          if worker and worker[0]["n"] > 1 else None),
    }


def cameras():
    found = {config.CAMERA}
    found.update(r["camera"] for r in _read("SELECT DISTINCT camera FROM violations") if r["camera"])
    found.update(load_zones_file().keys())
    return sorted(c for c in found if c)


# ------------------------------------------------------------------ zones
def load_zones_file():
    try:
        with open(config.ZONES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _load_meta():
    try:
        with open(config.ZONES_META_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, data):
    """Write a JSON file atomically (main.py may read it at the same moment)."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def frame_size():
    """(width, height) of the live frame, or of the newest snapshot, or None."""
    import cv2
    candidates = [config.LIVE_FRAME]
    snaps = sorted(Path(config.SNAP_DIR).glob("*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True) \
        if os.path.isdir(config.SNAP_DIR) else []
    candidates += [str(p) for p in snaps[:3]]
    for path in candidates:
        if os.path.exists(path):
            img = cv2.imread(path, cv2.IMREAD_REDUCED_GRAYSCALE_2)    # half size is enough to read the shape
            if img is not None:
                return img.shape[1] * 2, img.shape[0] * 2
    return None


def get_zones(camera):
    points = load_zones_file().get(camera, [])
    names = _load_meta().get(camera, [])
    size = frame_size()
    return {"camera": camera,
            "zones": [{"name": names[i] if i < len(names) and names[i] else f"Zone {i + 1}", "points": z}
                      for i, z in enumerate(points)],
            "frame": {"width": size[0], "height": size[1]} if size else None}


def validate_zones(zones, size):
    """Check zones from the editor. Returns (clean zones, list of error messages)."""
    from shapely.geometry import Polygon
    errors, clean = [], []
    if not isinstance(zones, list):
        return [], ["zones must be a list"]
    if len(zones) > 20:
        errors.append("at most 20 zones per camera")
    for i, z in enumerate(zones[:20]):
        label = f"Zone {i + 1}"
        if not isinstance(z, dict):
            errors.append(f"{label}: wrong format")
            continue
        name = str(z.get("name") or label).strip()[:40] or label
        pts = z.get("points")
        if not isinstance(pts, list) or not 3 <= len(pts) <= 100:
            errors.append(f"{name}: needs 3 to 100 points")
            continue
        try:
            pts = [[int(round(float(p[0]))), int(round(float(p[1])))] for p in pts]
        except (TypeError, ValueError, IndexError):
            errors.append(f"{name}: every point needs a number x and y")
            continue
        if size:
            w, h = size
            if any(not (0 <= x < w and 0 <= y < h) for x, y in pts):
                errors.append(f"{name}: all points must be inside the {w}×{h} frame")
                continue
        poly = Polygon(pts)
        if not poly.is_valid:
            errors.append(f"{name}: the outline crosses itself; move the points so the edges do not cross")
            continue
        if poly.area < 100:
            errors.append(f"{name}: the zone is too small")
            continue
        clean.append({"name": name, "points": pts})
    return clean, errors


def save_zones(camera, zones):
    """Validate and save. Returns (saved dict, errors)."""
    size = frame_size()
    clean, errors = validate_zones(zones, size)
    if errors:
        return None, errors
    data = load_zones_file()
    data[camera] = [z["points"] for z in clean]            # zones.json keeps the shared format
    _write_json(config.ZONES_FILE, data)
    meta = _load_meta()
    meta[camera] = [z["name"] for z in clean]
    _write_json(config.ZONES_META_FILE, meta)
    return get_zones(camera), []


# ------------------------------------------------------------------ settings
def telegram_configured():
    """True if .env has a token and chat id (the values themselves are never returned)."""
    try:
        from dotenv import dotenv_values
        env_path = config.ENV_FILE if os.path.isabs(config.ENV_FILE) else os.path.join(os.getcwd(), config.ENV_FILE)
        values = dotenv_values(env_path)
    except Exception:  # noqa: BLE001
        values = {}
    token = values.get("TELEGRAM_TOKEN") or os.environ.get("TELEGRAM_TOKEN")
    chat = values.get("TELEGRAM_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID")
    return bool(token and chat)


def read_settings_file():
    try:
        with open(config.SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        clean, _ = config.clean_settings(data if isinstance(data, dict) else {})
        return clean
    except (OSError, ValueError):
        return {}


def get_settings():
    saved = read_settings_file()
    values = {name: saved.get(name, config.DEFAULTS[name]) for name in config.EDITABLE}
    clips = {lang: all(os.path.exists(os.path.join(config.AUDIO_DIR, f"{k}_{lang}.wav"))
                       for k in ("helmet", "vest", "zone", "fall")) for lang in config.LANG_NAMES}
    return {"values": values, "defaults": config.DEFAULTS, "saved": bool(saved),
            "languages": [{"code": c, "name": n, "has_clips": clips[c]} for c, n in config.LANG_NAMES.items()],
            "telegram_configured": telegram_configured(),
            "note": "Changes apply the next time main.py starts."}


def save_settings(values):
    clean, errors = config.clean_settings(values)
    if errors:
        return None, errors
    merged = read_settings_file()
    merged.update(clean)
    _write_json(config.SETTINGS_FILE, merged)
    return get_settings(), {}


def reset_settings():
    if os.path.exists(config.SETTINGS_FILE):
        os.remove(config.SETTINGS_FILE)
    return get_settings()


# ------------------------------------------------------------------ health
def health():
    mtime, age = live_frame_info()
    running = age is not None and age <= config.DETECTOR_ALIVE_SEC
    ppe = os.path.exists(config.MODEL_PATH)
    info = detector_info() if running else {}
    return {
        "detector_running": running,
        "source": str(info.get("source") or "") or None,       # the video file main.py is playing
        "live_frame_age": round(age, 1) if age is not None else None,
        "database_ok": database_ok(),
        "model": {"ppe_model": ppe,
                  "name": os.path.basename(config.MODEL_PATH) if ppe else config.FALLBACK_MODEL,
                  "description": "PPE model (helmets and vests)" if ppe else "Stock model: people only, no PPE checks"},
        "telegram_configured": telegram_configured(),
        "site_name": config.SITE_NAME,
        "live_fps": config.LIVE_FPS,
        "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
