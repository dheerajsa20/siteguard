"""SiteGuard main loop (owner: Dheeraj).

Usage:
  python main.py                                   # uses config.VIDEO_SOURCE
  python main.py --source videos/test1.mp4
  python main.py --source 0                        # webcam
  python main.py --source rtsp://user:pass@ip:554/stream1 --camera cam2
  python main.py --no-display                      # no window (for testing)
Press q in the video window to quit.
"""
import argparse
import json
import os
import threading
import time
from collections import Counter

import cv2
import numpy as np

import config
import db
import detector
import rules
import alerts

COLOURS = {"ok": (60, 200, 60), "bad": (0, 0, 255), "helmet": (255, 200, 0), "vest": (0, 165, 255)}
SHORT = {"no_helmet": "no helmet", "no_vest": "no vest", "zone": "ZONE", "fall": "FALL"}


class LatestFrameReader:
    """Reads a live stream in a background thread and keeps only the newest frame,
    so a slow loop never falls behind an RTSP camera."""

    def __init__(self, cap):
        self.cap, self.frame, self.ok, self.stopped = cap, None, True, False
        self.lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stopped:
            ok, f = self.cap.read()
            with self.lock:
                self.ok, self.frame = ok, f
            if not ok:
                break

    def read(self):
        with self.lock:
            return self.ok, None if self.frame is None else self.frame.copy()

    def stop(self):
        self.stopped = True


def open_source(src):
    live = str(src).isdigit() or str(src).lower().startswith(("rtsp://", "http://", "https://"))
    cap = cv2.VideoCapture(int(src) if str(src).isdigit() else src)
    if not cap.isOpened():
        raise SystemExit(f"Could not open video source: {src}")
    return cap, live


def load_zones(camera):
    try:
        with open(config.ZONES_FILE) as f:
            return json.load(f).get(camera, [])
    except FileNotFoundError:
        return []


def draw(frame, det, zones, active, fps):
    overlay = frame.copy()
    for z in zones:
        cv2.fillPoly(overlay, [np.array(z, np.int32)], (0, 0, 255))
    frame = cv2.addWeighted(overlay, 0.25, frame, 0.75, 0)
    for z in zones:
        cv2.polylines(frame, [np.array(z, np.int32)], True, (0, 0, 255), 2)
    for x1, y1, x2, y2, _ in det.get("helmets", []):
        cv2.rectangle(frame, (x1, y1), (x2, y2), COLOURS["helmet"], 1)
    for x1, y1, x2, y2, _ in det.get("vests", []):
        cv2.rectangle(frame, (x1, y1), (x2, y2), COLOURS["vest"], 1)
    for tid, x1, y1, x2, y2 in det.get("persons", []):
        types = active.get(tid, set())
        col = COLOURS["bad"] if types else COLOURS["ok"]
        cv2.rectangle(frame, (x1, y1), (x2, y2), col, 2)
        label = f"ID {tid}" + (": " + ", ".join(SHORT[t] for t in sorted(types)) if types else "")
        cv2.putText(frame, label, (x1, max(15, y1 - 7)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)
    cv2.putText(frame, f"{fps:.1f} FPS", (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return frame


def save_live(frame):
    """Save the current annotated frame for the dashboard (write then rename, never half a file)."""
    os.makedirs(os.path.dirname(config.LIVE_FRAME) or ".", exist_ok=True)
    tmp = config.LIVE_FRAME + ".tmp.jpg"
    try:
        cv2.imwrite(tmp, frame)
        os.replace(tmp, config.LIVE_FRAME)
    except OSError:
        pass        # Windows: the dashboard is reading the file right now; skip this second


def main(argv=None):
    """argv: list of arguments (for tests); None means use the command line."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=config.VIDEO_SOURCE)
    ap.add_argument("--camera", default=config.CAMERA)
    ap.add_argument("--no-display", action="store_true")
    a = ap.parse_args(argv)

    db.init_db()
    zones = load_zones(a.camera)
    print(f"[main] {len(zones)} danger zone(s) for {a.camera}")
    cap, live = open_source(a.source)
    reader = LatestFrameReader(cap) if live else None

    counts = Counter()
    n_frames = n_processed = 0
    t_start = last_live = time.time()
    fps, det, active = 0.0, {}, {}
    try:
        while True:
            ok, frame = reader.read() if reader else cap.read()
            if not ok:
                if reader:
                    time.sleep(0.01)
                    if not reader.ok:
                        break
                    continue
                break
            if frame is None:
                continue
            n_frames += 1
            if n_frames % config.FRAME_SKIP == 0 or not det:
                t0 = time.time()
                try:
                    det = detector.detect(frame)
                    # video files: use the video's own clock, so the 3-second rule is right
                    # even when processing runs faster or slower than real time
                    now = time.time() if live else cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                    for v in rules.check(det, frame, zones, now):
                        counts[v["type"]] += 1
                        alerts.alert(v, frame, a.camera)
                    current = rules.current_violations(det, None, zones)
                    active = {tid: info["types"] for tid, info in current.items()}
                except Exception as e:  # noqa: BLE001  keep running whatever a module does
                    print(f"[main] error: {e}")
                n_processed += 1
                fps = 0.9 * fps + 0.1 * (1.0 / max(1e-6, time.time() - t0)) if fps else 1.0 / max(1e-6, time.time() - t0)
            shown = draw(frame, det, zones, active, fps)
            if time.time() - last_live >= 1.0:
                save_live(shown)
                last_live = time.time()
            if not a.no_display:
                cv2.imshow("SiteGuard (q to quit)", shown)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        if reader:
            reader.stop()
        cap.release()
        cv2.destroyAllWindows()
        alerts.flush(5)                # let the last snapshots/database rows finish writing
        secs = time.time() - t_start
        print(f"\n[main] {n_frames} frames, {n_processed} processed in {secs:.1f}s "
              f"({n_processed / max(secs, 1e-6):.1f} processed/s)")
        print("[main] alerts by type:", dict(counts) or "none")


if __name__ == "__main__":
    main()
