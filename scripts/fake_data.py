"""Fill the database with fake violations so the dashboard can be shown/tested
without running the cameras.

Adds 40 random rows spread over today and yesterday, each with a placeholder
snapshot image (snapshots/fake_*.jpg, clearly marked FAKE DATA).

Usage:
  python scripts/fake_data.py            # add 40 fake rows
  python scripts/fake_data.py -n 100     # add 100
  python scripts/fake_data.py --clear    # remove ONLY the fake rows and images (real data is kept)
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
WEIGHTS = {"no_helmet": 10, "no_vest": 8, "zone": 4, "fall": 1}   # falls are rare
LABELS = {"no_helmet": "NO HELMET", "no_vest": "NO VEST", "zone": "DANGER ZONE", "fall": "FALL"}


def placeholder(path, vtype, tid, camera, ts):
    img = np.full((360, 640, 3), (80, 37, 5), np.uint8)          # navy, like the dashboard
    x = random.randint(150, 450)
    cv2.rectangle(img, (x, 90), (x + 70, 320), (0, 0, 255), 3)
    cv2.putText(img, f"{LABELS[vtype]}  ID {tid}", (20, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    cv2.putText(img, f"FAKE DATA  {camera}  {ts}", (20, 345), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 134, 239), 2)
    cv2.imwrite(path, img)


def random_time(day_start, day_end):
    span = max(1, int((day_end - day_start).total_seconds()))
    return day_start + timedelta(seconds=random.randint(0, span - 1))


def add(n=40, seed=None):
    random.seed(seed)
    db.init_db()
    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    work_start = today.replace(hour=7) if now.hour >= 8 else today
    types = random.choices(list(WEIGHTS), weights=list(WEIGHTS.values()), k=n)
    for i, vtype in enumerate(types):
        if i % 2 == 0:
            when = random_time(work_start, now)                                          # today, until now
        else:
            when = random_time(yesterday.replace(hour=7), yesterday.replace(hour=18))   # yesterday
        ts = when.strftime("%Y-%m-%d %H:%M:%S")
        tid, camera = random.randint(1, 30), random.choice(["cam1", "cam2"])
        path = os.path.join(config.SNAP_DIR, f"{PREFIX}{when:%Y%m%d_%H%M%S}_{i}_{vtype}.jpg").replace("\\", "/")
        placeholder(path, vtype, tid, camera, ts)
        db.log_violation(ts, camera, tid, vtype, path)
    print(f"Added {n} fake violations (today and yesterday) to {config.DB_PATH}")


def clear():
    removed = 0
    if os.path.exists(config.DB_PATH):
        conn = sqlite3.connect(config.DB_PATH, timeout=5)
        try:
            removed = conn.execute("DELETE FROM violations WHERE snapshot LIKE ?", (f"%{PREFIX}%",)).rowcount
            conn.commit()
        except sqlite3.OperationalError:          # no table yet
            pass
        finally:
            conn.close()
    files = glob.glob(os.path.join(config.SNAP_DIR, PREFIX + "*.jpg"))
    for f in files:
        os.remove(f)
    print(f"Removed {removed} fake rows and {len(files)} fake images (real data kept)")
    return removed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=40, help="number of fake rows")
    ap.add_argument("--clear", action="store_true", help="remove the fake rows and images")
    ap.add_argument("--seed", type=int, help="random seed (same data every time)")
    a = ap.parse_args(argv)
    if a.clear:
        clear()
    else:
        add(a.n, a.seed)
    db.close()


if __name__ == "__main__":
    main()
