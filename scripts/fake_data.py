"""Fill the database with realistic SAMPLE incidents, so the dashboard and the web
console can be shown without a camera.

Adds incidents spread over today (up to now) and yesterday:
  * work shifts 08:00-18:00, busier after the start of the day and after lunch
  * two cameras, 25 workers (a few of them repeat offenders), falls are rare
  * older incidents are mostly acknowledged or resolved with a short note,
    recent ones are still open (stored in the console's incident_status table)
  * every incident has a placeholder snapshot (snapshots/fake_*.jpg) clearly
    marked SAMPLE DATA; the console labels these incidents "Sample"

Usage:
  python scripts/fake_data.py              # add 40 sample incidents
  python scripts/fake_data.py -n 120       # a busier site
  python scripts/fake_data.py --clear      # remove ONLY the sample incidents and images (real data is kept)
"""
import argparse
import glob
import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2          # noqa: E402
import numpy as np  # noqa: E402

import config  # noqa: E402
import db      # noqa: E402

PREFIX = "fake_"
WEIGHTS = {"no_helmet": 10, "no_vest": 8, "zone": 4, "fall": 1}
LABELS = {"no_helmet": "NO HELMET", "no_vest": "NO VEST", "zone": "DANGER ZONE", "fall": "FALL"}
HOURS = {8: 6, 9: 9, 10: 7, 11: 5, 12: 2, 13: 4, 14: 8, 15: 7, 16: 5, 17: 3}   # how busy each hour is
NOTES = {
    "no_helmet": ["Spoke to the worker; helmet back on.", "Helmet issued from the site store.",
                  "Reminded the crew at the toolbox talk."],
    "no_vest": ["Vest issued from the site store.", "Worker put the vest back on after the break."],
    "zone": ["Worker escorted out of the crane area.", "Barrier tape repaired at the zone edge.",
             "Banksman briefed; access to the zone closed."],
    "fall": ["First aid given; worker unhurt. Incident report filed.", "Slipped on wet formwork; area cleaned and marked."],
}
STATUS_SCHEMA = """CREATE TABLE IF NOT EXISTS incident_status (
  violation_id INTEGER PRIMARY KEY, status TEXT NOT NULL, note TEXT, updated_at TEXT)"""


def placeholder(path, vtype, tid, camera, ts, rng):
    """A simple site scene: ground, workers, the violator in a red box, SAMPLE DATA label."""
    h, w = 360, 640
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = (118, 124, 128)                                   # concrete
    img[:150] = (176, 160, 142)                                # sky / far wall
    cv2.rectangle(img, (40, 60), (220, 150), (92, 96, 104), -1)        # building under construction
    for x in range(40, 221, 30):
        cv2.line(img, (x, 60), (x, 150), (70, 74, 80), 2)
    cv2.line(img, (470, 20), (470, 150), (40, 160, 230), 4)            # crane mast
    cv2.line(img, (380, 30), (620, 30), (40, 160, 230), 4)
    if vtype == "zone":
        zone = np.array([[420, 250], [600, 240], [620, 340], [400, 345]], np.int32)
        overlay = img.copy()
        cv2.fillPoly(overlay, [zone], (60, 60, 230))
        img = cv2.addWeighted(overlay, 0.3, img, 0.7, 0)
        cv2.polylines(img, [zone], True, (60, 60, 230), 2)
    for _ in range(rng.randint(1, 3)):                         # other workers, wearing PPE
        x = rng.randint(30, 360)
        cv2.rectangle(img, (x, 200), (x + 26, 300), (60, 90, 40), -1)
        cv2.rectangle(img, (x + 2, 222), (x + 24, 258), (0, 140, 255), -1)
        cv2.ellipse(img, (x + 13, 196), (11, 7), 0, 180, 360, (0, 220, 255), -1)
    if vtype == "fall":
        x0, y0, x1, y1 = 430, 300, 540, 335                    # lying down
        cv2.rectangle(img, (x0, y0), (x1, y1), (90, 70, 50), -1)
    else:
        x0 = 470 if vtype == "zone" else rng.randint(250, 520)
        x0, y0, x1, y1 = x0, 195, x0 + 28, 305
        cv2.rectangle(img, (x0, y0 + 6), (x1, y1), (90, 70, 50), -1)
        if vtype != "no_vest":
            cv2.rectangle(img, (x0 + 2, y0 + 28), (x1 - 2, y0 + 62), (0, 140, 255), -1)
        if vtype != "no_helmet":
            cv2.ellipse(img, (x0 + 14, y0 + 4), (11, 7), 0, 180, 360, (0, 220, 255), -1)
    cv2.rectangle(img, (x0 - 6, y0 - 12), (x1 + 6, y1 + 6), (0, 0, 255), 2)
    cv2.putText(img, f"{LABELS[vtype]}  ID {tid}", (max(5, x0 - 6), y0 - 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)
    cv2.rectangle(img, (0, h - 26), (w, h), (30, 20, 10), -1)
    cv2.putText(img, f"SAMPLE DATA  {camera}  {ts}", (10, h - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 170, 255), 1)
    cv2.imwrite(path, img)


def times_for_day(day_start, count, until, rng):
    """`count` random times on one day, following the busy hours, never after `until`."""
    hours = [hh for hh in HOURS if day_start + timedelta(hours=hh) < until] or [0]
    out = []
    for _ in range(count):
        hh = rng.choices(hours, weights=[HOURS.get(x, 1) for x in hours])[0]
        t = day_start + timedelta(hours=hh, seconds=rng.randint(0, 3599))
        out.append(min(t, until - timedelta(seconds=rng.randint(5, 600))))
    return sorted(out)


def add(n=40, seed=None):
    rng = random.Random(seed)
    db.init_db()
    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    n_today = n // 2
    times = times_for_day(yesterday, n - n_today, today, rng) + times_for_day(today, n_today, now, rng)
    workers = list(range(1, 26))
    regulars = rng.sample(workers, 3)                          # a few repeat offenders
    statuses = []
    for i, when in enumerate(times):
        vtype = rng.choices(list(WEIGHTS), weights=list(WEIGHTS.values()))[0]
        tid = rng.choice(regulars) if rng.random() < 0.3 else rng.choice(workers)
        camera = rng.choices(["cam1", "cam2"], weights=[3, 2])[0]
        ts = when.strftime("%Y-%m-%d %H:%M:%S")
        path = os.path.join(config.SNAP_DIR, f"{PREFIX}{when:%Y%m%d_%H%M%S}_{i}_{vtype}.jpg").replace("\\", "/")
        placeholder(path, vtype, tid, camera, ts, rng)
        db.log_violation(ts, camera, tid, vtype, path)
        age_h = (now - when).total_seconds() / 3600
        r = rng.random()
        if age_h > 12:
            status = "resolved" if r < 0.75 else "acknowledged" if r < 0.92 else "open"
        elif age_h > 1.5:
            status = "resolved" if r < 0.45 else "acknowledged" if r < 0.75 else "open"
        else:
            status = "acknowledged" if r < 0.2 else "open"
        if status != "open":
            done = min(now, when + timedelta(minutes=rng.randint(2, 40)))
            note = rng.choice(NOTES[vtype]) if status == "resolved" or rng.random() < 0.4 else ""
            statuses.append((path, status, note, done.strftime("%Y-%m-%d %H:%M:%S")))
    db.close()
    conn = sqlite3.connect(config.DB_PATH, timeout=5)
    try:
        conn.execute(STATUS_SCHEMA)
        for path, status, note, done in statuses:
            row = conn.execute("SELECT id FROM violations WHERE snapshot = ?", (path,)).fetchone()
            if row:
                conn.execute("INSERT OR REPLACE INTO incident_status VALUES (?, ?, ?, ?)", (row[0], status, note, done))
        conn.commit()
    finally:
        conn.close()
    print(f"Added {n} SAMPLE incidents (today until now, and yesterday) to {config.DB_PATH}")


def clear():
    removed = 0
    if os.path.exists(config.DB_PATH):
        conn = sqlite3.connect(config.DB_PATH, timeout=5)
        try:
            # only files NAMED fake_*  ("_" is a wildcard in LIKE, so it is escaped)
            like = ("%/" + PREFIX.replace("_", "\\_") + "%",)
            try:
                conn.execute("DELETE FROM incident_status WHERE violation_id IN "
                             "(SELECT id FROM violations WHERE snapshot LIKE ? ESCAPE '\\')", like)
            except sqlite3.OperationalError:          # no incident_status table: console never used
                pass
            removed = conn.execute("DELETE FROM violations WHERE snapshot LIKE ? ESCAPE '\\'", like).rowcount
            conn.commit()
        except sqlite3.OperationalError:              # no table yet
            pass
        finally:
            conn.close()
    files = glob.glob(os.path.join(config.SNAP_DIR, PREFIX + "*.jpg"))
    for f in files:
        os.remove(f)
    print(f"Removed {removed} sample incidents and {len(files)} sample images (real data kept)")
    return removed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=40, help="number of sample incidents")
    ap.add_argument("--clear", action="store_true", help="remove the sample incidents and images")
    ap.add_argument("--seed", type=int, help="random seed (same data every time)")
    a = ap.parse_args(argv)
    if a.clear:
        clear()
    else:
        add(a.n, a.seed)
    db.close()


if __name__ == "__main__":
    main()
