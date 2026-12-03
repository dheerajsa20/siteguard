"""SiteGuard main loop (owner: Dheeraj).

Usage:
  python main.py                                   # uses config.VIDEO_SOURCE
  python main.py --source videos/test1.mp4
  python main.py --source 0                        # webcam
  python main.py --source rtsp://user:pass@ip:554/stream1 --camera cam2   # CCTV camera / recorder
  python main.py --source http://192.168.1.20:8080/video  # phone camera ("IP Webcam" app)
  python main.py --no-display                      # no window (for testing)
  python main.py --source videos/demo.mp4 --loop   # replay forever (exhibition)
  python main.py --source videos/test1.mp4 --save out.mp4   # also save the annotated video
  python main.py --source videos/demo.mp4 --loop --realtime  # play the video at its normal speed
Press q in the video window to quit. Only one detector runs at a time (a second one stops with a message).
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
LABEL_COLOURS = {"person": (255, 80, 0), "good": (0, 200, 0), "bad": (0, 0, 255)}   # BGR: blue, green, red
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


def is_live(src):
    return str(src).isdigit() or str(src).lower().startswith(("rtsp://", "http://", "https://"))


def open_source(src):
    live = is_live(src)
    # RTSP over TCP: no grey, smeared frames when Wi-Fi drops packets (UDP, OpenCV's default)
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
    cap = cv2.VideoCapture(int(src) if str(src).isdigit() else src)
    if not cap.isOpened():
        raise SystemExit(source_error(src, live))
    return cap, live


def source_error(src, live):
    """Why a source did not open, in words that fit it: a camera, a missing file, or a file OpenCV cannot read."""
    name = source_label(src)
    if live:
        if str(src).isdigit():
            return (f"Could not open {name}. Is a camera connected, and is it not in use by another app? "
                    f"(Mac: System Settings > Privacy & Security > Camera: allow Terminal.)")
        return (f"Could not open video source: {name}. Check the address, user name and password, "
                f"and that this laptop is on the same network as the camera.")
    if not os.path.exists(src):
        folder = os.path.dirname(src) or "."
        try:
            videos = sorted(f for f in os.listdir(folder) if not f.startswith("."))
        except OSError:
            videos = []
        found = f" Files in {folder}: {', '.join(videos)}" if videos else ""
        return f"The video file was not found: {src}.{found}"
    return (f"The video file {name} exists but could not be read. It may use a format OpenCV cannot "
            f"decode (iPhone videos are often HEVC/H.265 or .mov). Convert it to H.264 MP4, e.g.: "
            f"python scripts/convert_video.py \"{src}\"")


def reopen_live(src, reader, cap):
    """The camera stream stopped (network blip, camera rebooted): try again every 2 s until it is back."""
    reader.stop()
    cap.release()
    while True:
        print(f"[main] lost the camera ({source_label(src)}); reconnecting in 2 s ... (Ctrl+C to stop)")
        time.sleep(2)
        try:
            cap, _ = open_source(src)
        except SystemExit:
            continue
        print("[main] camera connected again")
        return LatestFrameReader(cap), cap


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


def put_label(frame, text, x, y, colour, scale=0.5):
    """Text on a filled box above (x, y), readable on any background."""
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)
    y = max(th + base + 2, y)
    cv2.rectangle(frame, (x, y - th - base - 4), (x + tw + 6, y), colour, -1)
    cv2.putText(frame, text, (x + 3, y - base - 1), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 1, cv2.LINE_AA)


def corner_box(frame, x1, y1, x2, y2, colour, t=2):
    """Thin box with thick corners."""
    cv2.rectangle(frame, (x1, y1), (x2, y2), colour, 1)
    n = max(6, min(30, (x2 - x1) // 5, (y2 - y1) // 5))
    for (cx, cy, dx, dy) in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)):
        cv2.line(frame, (cx, cy), (cx + dx * n, cy), colour, t + 1)
        cv2.line(frame, (cx, cy), (cx, cy + dy * n), colour, t + 1)


def draw_labels(frame, det, active):
    """Every detection with its class name and confidence ("0.94 Construction-Hat"): people blue,
    PPE green, missing PPE red, and "Attention!" while anything is wrong."""
    h, w = frame.shape[:2]
    scale = max(0.4, min(0.9, w / 2560))          # 0.5 at 1280 px wide, 0.75 at 1920
    for name, conf, x1, y1, x2, y2, kind in det.get("labels", []):
        colour = LABEL_COLOURS[kind]
        corner_box(frame, x1, y1, x2, y2, colour)
        put_label(frame, f"{conf:.2f} {name}", x1, y1 - 2, colour, scale)
    if not det.get("labels"):        # older detector results (tests): helmet / vest boxes only
        for key, colour in (("helmets", "good"), ("vests", "good"), ("no_helmets", "bad"), ("no_vests", "bad")):
            for x1, y1, x2, y2, conf in det.get(key, []):
                corner_box(frame, x1, y1, x2, y2, LABEL_COLOURS[colour])
                put_label(frame, f"{conf:.2f} {key.rstrip('s').replace('_', '-')}", x1, y1 - 2,
                          LABEL_COLOURS[colour], scale)
    conf_of = det.get("person_conf", {})
    for tid, x1, y1, x2, y2 in det.get("persons", []):
        types = active.get(tid, set())
        colour = LABEL_COLOURS["bad"] if types else LABEL_COLOURS["person"]
        corner_box(frame, x1, y1, x2, y2, colour, 3 if types else 2)
        text = f"{conf_of[tid]:.2f} Person" if tid in conf_of else "Person"
        if config.SHOW_IDS:
            text += f" #{tid}"
        if types:
            text += ": " + ", ".join(SHORT[t] for t in sorted(types))
        put_label(frame, text, x1, y1 + int(36 * scale), colour, scale)    # inside, below the top edge:
                                                                            # the helmet label sits above it
    cv2.putText(frame, "SITEGUARD - CONSTRUCTION SAFETY DETECTION", (12, int(40 * scale) + 8), cv2.FONT_HERSHEY_SIMPLEX,
                1.2 * scale, (255, 255, 255), 2, cv2.LINE_AA)
    if any(active.values()) or any(k == "bad" for *_, k in det.get("labels", [])):
        text_scale = 2.2 * scale
        (tw, th), _ = cv2.getTextSize("Attention!", cv2.FONT_HERSHEY_SIMPLEX, text_scale, 3)
        cv2.putText(frame, "Attention!", (w - tw - 20, h - 24), cv2.FONT_HERSHEY_SIMPLEX, text_scale,
                    (0, 0, 255), 3, cv2.LINE_AA)
    return frame


def draw(frame, det, zones, active, fps):
    if config.DRAW_STYLE == "labels":
        frame = draw_labels(draw_zone_layer(frame, zones), det, active)
        return draw_fps(frame, fps) if fps is not None else frame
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
    text = f"{fps:.1f} FPS"
    (tw, _), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)
    cv2.putText(frame, text, (frame.shape[1] - tw - 12, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
    return frame


def _state_dir():
    return os.path.dirname(config.LIVE_FRAME) or "."


def single_instance():
    """Lock a file for as long as this detector runs. A second main.py would write the same live
    frame and play its own (maybe older) video in between: the console then showed the wrong
    clip and jumped between two videos. Returns the open lock file; close it to release."""
    os.makedirs(_state_dir(), exist_ok=True)
    f = open(os.path.join(_state_dir(), "detector.lock"), "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise SystemExit("Another SiteGuard detector (main.py) is already running, maybe with an older video.\n"
                         "Close its window (the \"SiteGuard detector\" window, or press q in its video window), "
                         "then start again. run_console.bat and run_demo.bat close it for you.")
    return f


def source_label(src):
    """What the console shows as the source: the video file name, never a camera password."""
    s = str(src)
    if s.isdigit():
        return f"webcam {s}"
    if "://" in s:
        from urllib.parse import urlsplit
        try:
            host = urlsplit(s).hostname
        except ValueError:
            host = None
        return f"IP camera {host}" if host else "IP camera"      # user name and password left out
    return os.path.basename(s)


def write_detector_info(src, camera):
    try:
        with open(os.path.join(_state_dir(), "detector.json"), "w", encoding="utf-8") as f:
            json.dump({"source": source_label(src), "camera": camera, "pid": os.getpid(),
                       "started": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
    except OSError as e:
        print(f"[main] could not write detector.json: {e}")


def remove_detector_info():
    path = os.path.join(_state_dir(), "detector.json")
    try:
        with open(path, encoding="utf-8") as f:
            mine = json.load(f).get("pid") == os.getpid()
        if mine:
            os.remove(path)
    except (OSError, ValueError, AttributeError):
        pass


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
    if config.DRAW_STYLE == "labels":
        items = [(LABEL_COLOURS["person"], "worker"), (LABEL_COLOURS["good"], "safety gear found"),
                 (LABEL_COLOURS["bad"], "missing gear / violation"), ((0, 0, 255), "danger zone (red area)")]
    else:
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
    # run_console.bat passes the source in SITEGUARD_SOURCE: camera addresses with & or ? survive that,
    # and the password never appears in a window title
    ap.add_argument("--source", default=os.environ.get("SITEGUARD_SOURCE") or config.VIDEO_SOURCE)
    ap.add_argument("--camera", default=config.CAMERA)
    ap.add_argument("--no-display", action="store_true", help="no window (for testing)")
    ap.add_argument("--loop", action="store_true", help="replay a video file forever (exhibition demo)")
    ap.add_argument("--save", help="also write the annotated video to this .mp4 file")
    ap.add_argument("--max-frames", type=int, default=0, help="stop after this many frames (0 = no limit)")
    ap.add_argument("--realtime", action="store_true",
                    help="video files: play at the video's own speed (drop frames when the computer is too "
                         "slow, wait when it is too fast) instead of as fast as detection runs")
    a = ap.parse_args(argv)

    lock = single_instance()
    try:
        return run(a)
    finally:
        remove_detector_info()
        lock.close()


def run(a):
    print(f"[main] source: {source_label(a.source)}")
    db.init_db()
    zones = load_zones(a.camera)
    print(f"[main] {len(zones)} danger zone(s) for {a.camera}")
    cap, live = open_source(a.source)
    write_detector_info(a.source, a.camera)
    reader = LatestFrameReader(cap) if live else None
    pace = a.realtime and not live
    if a.loop and live:
        print("[main] --loop only works with video files; ignoring it for a live camera")
    win = "SiteGuard (q to quit)"

    counts = Counter()
    n_frames = n_processed = loops = frames_this_loop = 0
    clock_offset = video_t = 0.0      # --loop: the clock keeps counting up when the video restarts
    t_start = last_live = play_start = time.time()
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
                        reader, cap = reopen_live(a.source, reader, cap)
                    continue
                if a.loop and frames_this_loop > 0:          # video ended: start it again
                    clock_offset += video_t + 1.0 / (cap.get(cv2.CAP_PROP_FPS) or 25)
                    cap.release()
                    cap, _ = open_source(a.source)
                    play_start = time.time()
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
            if pace:
                behind = (time.time() - play_start) - video_t
                if behind < 0:
                    time.sleep(min(-behind, 0.5))         # faster than the video: wait for it
                elif behind > 0.2 and frames_this_loop > 1:
                    continue                              # slower: drop this frame to catch up
            fresh = False
            if n_frames % config.FRAME_SKIP == 0 or not det:
                fresh = True
                t0 = time.time()
                try:
                    det = detector.detect(frame)
                    now = time.time() if live else clock_offset + video_t
                    for v in rules.check(det, frame, zones, now):
                        counts[v["type"]] += 1
                        alerts.alert(v, frame, a.camera)
                        flash.setdefault(v["track_id"], {})[v["type"]] = time.time() + config.ALERT_SHOW_SEC
                    active = rules.active_types()          # what the alarms are based on, so the
                                                           # labels match them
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
            # the live frame for the console: only frames detected just now (on the others the boxes
            # are from an earlier frame and lag behind moving workers, which looked like jumping boxes)
            send_live = fresh and time.time() - last_live >= 1.0 / max(1, config.LIVE_FPS)
            if not (send_live or a.save or not a.no_display):
                if a.max_frames and n_frames >= a.max_frames:
                    break
                continue                                  # nobody sees this frame: do not draw it
            # boxes and labels (the console draws the zones itself)
            live_img = draw(frame, det, zones if config.LIVE_SHOW_ZONES else [], shown_types, None)
            if send_live:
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
