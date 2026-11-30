"""Draw danger zones on the camera view (owner: Dheeraj).

Usage:  python draw_zones.py --source videos/test1.mp4 --camera cam1
        python draw_zones.py --source site_photo.jpg --camera cam1     # a photo works too
        python draw_zones.py --source videos/test1.mp4 --list          # print zones, no window
Keys:   left click = add point | n = close polygon | u = undo point
        c = clear all | s = save to zones.json | q = quit
Tip: use a photo/video taken from exactly the camera position used on the day.
"""
import argparse
import json
import os

import cv2
import numpy as np

import config

HELP = "click: add point | n: close zone | u: undo | c: clear | s: save | q: quit"
IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def load_zones(camera):
    if os.path.exists(config.ZONES_FILE):
        with open(config.ZONES_FILE) as f:
            return json.load(f).get(camera, [])
    return []


def save_zones(camera, zones):
    data = {}
    if os.path.exists(config.ZONES_FILE):
        with open(config.ZONES_FILE) as f:
            data = json.load(f)
    data[camera] = zones
    with open(config.ZONES_FILE, "w") as f:
        json.dump(data, f, indent=1)
    print(f"Saved {len(zones)} zone(s) for {camera} to {os.path.abspath(config.ZONES_FILE)}")


def first_frame(source):
    """The picture to draw on: an image file, or the first frame of a video/webcam."""
    if str(source).lower().endswith(IMAGE_TYPES):
        img = cv2.imread(source)
        if img is None:
            raise SystemExit(f"Could not read image {source}")
        return img
    cap = cv2.VideoCapture(int(source) if str(source).isdigit() else source)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise SystemExit(f"Could not read a frame from {source}")
    return frame


def draw(base, zones, current):
    img = base.copy()
    overlay = img.copy()
    for z in zones:
        cv2.fillPoly(overlay, [np.array(z, np.int32)], (0, 0, 255))
    img = cv2.addWeighted(overlay, 0.35, img, 0.65, 0)
    for z in zones:
        cv2.polylines(img, [np.array(z, np.int32)], True, (0, 0, 255), 2)
    for i, p in enumerate(current):
        cv2.circle(img, tuple(p), 5, (0, 255, 255), -1)
        if i:
            cv2.line(img, tuple(current[i - 1]), tuple(p), (0, 255, 255), 2)
    cv2.rectangle(img, (0, 0), (img.shape[1], 30), (0, 0, 0), -1)
    cv2.putText(img, HELP, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
    return img


def check_zones(zones, width, height):
    """Problems with the saved zones for a frame of this size (empty list = all good)."""
    problems = []
    for i, z in enumerate(zones):
        if len(z) < 3:
            problems.append(f"zone {i + 1} has only {len(z)} points")
        outside = [p for p in z if not (0 <= p[0] < width and 0 <= p[1] < height)]
        if outside:
            problems.append(f"zone {i + 1} has points outside the {width}x{height} frame: {outside} "
                            f"(drawn on a different resolution?)")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=config.VIDEO_SOURCE, help="video, image file, or 0 for webcam")
    ap.add_argument("--camera", default=config.CAMERA)
    ap.add_argument("--list", action="store_true", help="print the saved zones and check them (no window)")
    a = ap.parse_args(argv)

    base = first_frame(a.source)
    zones = load_zones(a.camera)
    if a.list:
        h, w = base.shape[:2]
        print(f"{a.camera}: {len(zones)} zone(s) in {config.ZONES_FILE}, frame {w}x{h}")
        for i, z in enumerate(zones):
            print(f"  zone {i + 1}: {z}")
        problems = check_zones(zones, w, h)
        for p in problems:
            print("  WARNING:", p)
        if not problems:
            print("  zones OK")
        return problems
    current = []
    win = "Draw danger zones"
    # WINDOW_NORMAL can be resized; OpenCV still reports clicks in original image pixels
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win, min(1280, base.shape[1]), min(720, base.shape[0]))

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            current.append([int(x), int(y)])

    cv2.setMouseCallback(win, on_mouse)
    while True:
        cv2.imshow(win, draw(base, zones, current))
        k = cv2.waitKey(30) & 0xFF
        if k == ord("n"):
            if len(current) >= 3:
                zones.append(current.copy())
                current.clear()
            else:
                print("A zone needs at least 3 points.")
        elif k == ord("u") and current:
            current.pop()
        elif k == ord("c"):
            zones.clear()
            current.clear()
        elif k == ord("s"):
            if len(current) >= 3:          # close an unfinished zone before saving
                zones.append(current.copy())
                current.clear()
            save_zones(a.camera, zones)
        elif k == ord("q") or cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
            break
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
