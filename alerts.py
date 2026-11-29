"""Alerts (owner: Yashwanth).

STARTER VERSION: saves a snapshot, logs to the database and prints the alert.
It does NOT play sound or send Telegram yet.
Yashwanth: add non-blocking voice playback (pygame) and Telegram, keeping alert()'s
name and arguments. See the alerts.py cards on the build board.
"""
import os
import threading
from datetime import datetime

import cv2

import config
import db

LABELS = {"no_helmet": "NO HELMET", "no_vest": "NO VEST", "zone": "DANGER ZONE", "fall": "FALL"}


def _save_snapshot(violation, frame):
    os.makedirs(config.SNAP_DIR, exist_ok=True)
    img = frame.copy()
    x1, y1, x2, y2 = violation["box"]
    cv2.rectangle(img, (x1, y1), (x2, y2), (0, 0, 255), 3)
    cv2.putText(img, f"{LABELS.get(violation['type'], violation['type'])}  ID {violation['track_id']}",
                (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(config.SNAP_DIR, f"{stamp}_{violation['track_id']}_{violation['type']}.jpg").replace("\\", "/")
    cv2.imwrite(path, img)
    return path


def _work(violation, frame, camera):
    try:
        path = _save_snapshot(violation, frame)
        db.log_violation(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), camera,
                         violation["track_id"], violation["type"], path)
        print(f"[ALERT] {LABELS.get(violation['type'])} - worker {violation['track_id']} - {camera} -> {path}")
    except Exception as e:  # noqa: BLE001
        print(f"[alerts] error: {e}")


def alert(violation, frame, camera="cam1"):
    """Contract: handle one confirmed violation without blocking the video loop."""
    threading.Thread(target=_work, args=(violation, frame.copy(), camera), daemon=True).start()
