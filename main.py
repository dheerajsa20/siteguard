"""SiteGuard main loop (owner: Dheeraj).

Usage:
  python main.py                                   # uses config.VIDEO_SOURCE
  python main.py --source videos/test1.mp4
  python main.py --source 0                        # webcam
  python main.py --source rtsp://user:pass@ip:554/stream1 --camera cam2
  python main.py --no-display                      # no window (for testing)
  python main.py --source videos/demo.mp4 --loop   # replay forever (exhibition)
  python main.py --source videos/test1.mp4 --save out.mp4   # also save the annotated video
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


def zones_file_mtime():
    try:
        return os.path.getmtime(config.ZONES_FILE)
    except OSError:
        return None


def load_zones(camera):
    try:
        with open(config.ZONES_FILE) as f:
            return json.load(f).get(camera, [])
    except FileNotFoundError:
        return []


def draw_zone_layer(frame, zones):
    """Red see-through danger zones."""
    if not zones:
        return frame
    overlay = frame.copy()
    for z in zones:
        cv2.fillPoly(overlay, [np.array(z, np.int32)], (0, 0, 255))
    frame = cv2.addWeighted(overlay, 0.25, frame, 0.75, 0)
    for z in zones:
        cv2.polylines(frame, [np.array(z, np.int32)], True, (0, 0, 255), 2)
    return frame


def draw(frame, det, zones, active, fps):
    frame = draw_zone_layer(frame, zones)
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
    if fps is not None:
        draw_fps(frame, fps)
    return frame


def draw_fps(frame, fps):
    cv2.putText(frame, f"{fps:.1f} FPS", (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return frame


def save_live(frame):
    """Save the current annotated frame for the dashboard/console (write then rename, never half a file)."""
    os.makedirs(os.path.dirname(config.LIVE_FRAME) or ".", exist_ok=True)
    tmp = config.LIVE_FRAME + ".tmp.jpg"
    try:
        cv2.imwrite(tmp, frame, [cv2.IMWRITE_JPEG_QUALITY, config.LIVE_JPEG_QUALITY])
        os.replace(tmp, config.LIVE_FRAME)
    except OSError:
        pass        # Windows: the dashboard is reading the file right now; skip this second


def draw_legend(frame, show_keys=True):
    """Small colour key in the bottom-left corner, so visitors understand the boxes."""
    items = [(COLOURS["ok"], "safe worker"), (COLOURS["bad"], "violation"),
             (COLOURS["helmet"], "helmet"), (COLOURS["vest"], "vest"), ((0, 0, 255), "danger zone (red area)")]
    h = 22 * len(items) + (28 if show_keys else 10)
    y0 = frame.shape[0] - h - 10
    overlay = frame.copy()
    cv2.rectangle(overlay, (10, y0), (250, y0 + h), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.55, frame, 0.45, 0, frame)
    for i, (col, text) in enumerate(items):
        y = y0 + 20 + 22 * i
        cv2.rectangle(frame, (20, y - 11), (36, y + 3), col, -1 if text.startswith("danger") else 2)
        cv2.putText(frame, text, (46, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    if show_keys:
        cv2.putText(frame, "q = quit", (20, y0 + h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
    return frame


def main(argv=None):
    """argv: list of arguments (for tests); None means use the command line."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=config.VIDEO_SOURCE)
    ap.add_argument("--camera", default=config.CAMERA)
    ap.add_argument("--no-display", action="store_true", help="no window (for testing)")
    ap.add_argument("--loop", action="store_true", help="replay a video file forever (exhibition demo)")
    ap.add_argument("--save", help="also write the annotated video to this .mp4 file")
    ap.add_argument("--max-frames", type=int, default=0, help="stop after this many frames (0 = no limit)")
    a = ap.parse_args(argv)

    db.init_db()
    zones = load_zones(a.camera)
    print(f"[main] {len(zones)} danger zone(s) for {a.camera}")
    cap, live = open_source(a.source)
    reader = LatestFrameReader(cap) if live else None
    if a.loop and live:
        print("[main] --loop only works with video files; ignoring it for a live camera")
    win = "SiteGuard (q to quit)"

    counts = Counter()
    n_frames = n_processed = loops = frames_this_loop = 0
    clock_offset = video_t = 0.0      # --loop: the clock keeps counting up when the video restarts
    t_start = last_live = time.time()
    fps, det, active = 0.0, {}, {}
    flash = {}                        # track_id -> {type: show-until time}, keeps alert labels on screen
    writer = None
    zones_mtime, last_zone_check = zones_file_mtime(), time.time()
    try:
        while True:
            ok, frame = reader.read() if reader else cap.read()
            if not ok:
                if reader:
                    time.sleep(0.01)
                    if not reader.ok:
                        break
                    continue
                if a.loop and frames_this_loop > 0:          # video ended: start it again
                    clock_offset += video_t + 1.0 / (cap.get(cv2.CAP_PROP_FPS) or 25)
                    cap.release()
                    cap, _ = open_source(a.source)
                    loops += 1
                    frames_this_loop = 0
                    print(f"[main] replaying the video (loop {loops})")
                    continue
                break
            if frame is None:
                continue
            n_frames += 1
            frames_this_loop += 1
            if not live:
                # video files: use the video's own clock, so the 3-second rule is right
                # even when processing runs faster or slower than real time
                video_t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            if n_frames % config.FRAME_SKIP == 0 or not det:
                t0 = time.time()
                try:
                    det = detector.detect(frame)
                    now = time.time() if live else clock_offset + video_t
                    for v in rules.check(det, frame, zones, now):
                        counts[v["type"]] += 1
                        alerts.alert(v, frame, a.camera)
                        flash.setdefault(v["track_id"], {})[v["type"]] = time.time() + config.ALERT_SHOW_SEC
                    # the overlay shows CONFIRMED violations (same decision as the alerts),
                    # not one frame's raw guess, so labels do not flicker
                    active = {p[0]: rules.confirmed_types(p[0]) for p in det.get("persons", [])}
                except Exception as e:  # noqa: BLE001  keep running whatever a module does
                    print(f"[main] error: {e}")
                n_processed += 1
                fps = 0.9 * fps + 0.1 * (1.0 / max(1e-6, time.time() - t0)) if fps else 1.0 / max(1e-6, time.time() - t0)
            # the web console's zone editor may have changed zones.json: reload it (checked once a second)
            if time.time() - last_zone_check >= 1.0:
                last_zone_check = time.time()
                if zones_file_mtime() != zones_mtime:
                    zones_mtime = zones_file_mtime()
                    zones = load_zones(a.camera)
                    rules.zones_changed()
                    print(f"[main] zones.json changed: {len(zones)} danger zone(s) for {a.camera}")
            # what is wrong now, plus alerts raised in the last few seconds (e.g. FALL)
            wall = time.time()
            shown_types = {tid: set(types) for tid, types in active.items()}
            for tid, recent in flash.items():
                shown_types.setdefault(tid, set()).update(t for t, until in recent.items() if until > wall)
            # the live frame for the console: boxes and labels (the console draws the zones itself)
            live_img = draw(frame, det, zones if config.LIVE_SHOW_ZONES else [], shown_types, None)
            if time.time() - last_live >= 1.0 / max(1, config.LIVE_FPS):
                save_live(live_img)
                last_live = time.time()
            # the window and the saved video also get the red zones and the colour legend
            shown = live_img
            if a.save or not a.no_display:
                shown = live_img.copy() if config.LIVE_SHOW_ZONES else draw_zone_layer(live_img, zones)
                shown = draw_legend(draw_fps(shown, fps), show_keys=not a.no_display)
            if a.save:
                if writer is None:
                    src_fps = cap.get(cv2.CAP_PROP_FPS)
                    src_fps = src_fps if 0 < src_fps < 121 else 25
                    writer = cv2.VideoWriter(a.save, cv2.VideoWriter_fourcc(*"mp4v"), src_fps,
                                             (shown.shape[1], shown.shape[0]))
                writer.write(shown)
            if not a.no_display:
                cv2.imshow(win, shown)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
                if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:    # window closed with X
                    break
            if a.max_frames and n_frames >= a.max_frames:
                break
    except KeyboardInterrupt:
        pass
    finally:
        if reader:
            reader.stop()
        cap.release()
        if writer is not None:
            writer.release()
            print(f"[main] saved annotated video to {a.save}")
        cv2.destroyAllWindows()
        alerts.flush(5)                # let the last snapshots/database rows finish writing
        secs = time.time() - t_start
        print(f"\n[main] {n_frames} frames, {n_processed} processed in {secs:.1f}s "
              f"({n_processed / max(secs, 1e-6):.1f} processed/s)")
        print("[main] alerts by type:", dict(counts) or "none")
    return counts


if __name__ == "__main__":
    main()
