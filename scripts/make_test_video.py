"""Make a synthetic test video: videos/synthetic.mp4 (10 s, 1280x720, 25 FPS).

Coloured rectangles stand in for people, so the whole pipeline can be tested
without a camera or a trained model:

  * Worker 1 (BLUE body, no helmet, no vest) walks from the left into the
    danger zone on the right, stands there, and at 7 s "falls" (the box
    turns from tall to wide) and stays lying down.
  * Worker 2 (GREEN body, YELLOW helmet, ORANGE vest) walks back and forth
    on the left. It is always safe.

tests/fake_detector.py finds these colours in each frame and returns them in
the same format as detector.detect().

Usage:  python scripts/make_test_video.py [--out videos/synthetic.mp4]
"""
import argparse
import os

import cv2
import numpy as np

W, H, FPS, SECONDS = 1280, 720, 25, 10

# Colours (BGR). Strong, saturated colours survive video compression.
BACKGROUND = (90, 90, 90)
UNSAFE_BODY = (255, 0, 0)      # blue
SAFE_BODY = (0, 255, 0)        # green
HELMET = (0, 255, 255)         # yellow
VEST = (0, 128, 255)           # orange

# The danger zone used by the tests (a polygon in zones.json format).
ZONE = [[900, 480], [1240, 480], [1240, 710], [900, 710]]

STAND_W, STAND_H = 80, 220     # standing worker size in pixels
FALL_START, FALL_TIME = 7.0, 0.4   # worker 1 falls at 7 s, taking 0.4 s


def unsafe_box(t):
    """Box (x1, y1, x2, y2) of worker 1 at time t seconds."""
    feet_y = 650
    cx = 150 + (1050 - 150) * min(t, 6.0) / 6.0       # walk for 6 s, then stop
    if t < FALL_START:
        w, h = STAND_W, STAND_H
    else:                                             # tall -> wide over FALL_TIME seconds
        k = min(1.0, (t - FALL_START) / FALL_TIME)
        w = STAND_W + (STAND_H - STAND_W) * k
        h = STAND_H + (STAND_W - STAND_H) * k
    return int(cx - w / 2), int(feet_y - h), int(cx + w / 2), feet_y


def safe_box(t):
    """Box of worker 2: walks between x=200 and x=700, period 5 s."""
    phase = (t % 5.0) / 5.0
    cx = 200 + 500 * (1 - abs(2 * phase - 1))         # triangle wave
    feet_y = 420
    return int(cx - STAND_W / 2), feet_y - STAND_H, int(cx + STAND_W / 2), feet_y


def draw_frame(t):
    img = np.full((H, W, 3), BACKGROUND, np.uint8)
    cv2.polylines(img, [np.array(ZONE, np.int32)], True, (40, 40, 40), 2)   # dark outline only
    cv2.putText(img, f"SiteGuard synthetic test  t={t:4.1f}s", (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (230, 230, 230), 2)

    x1, y1, x2, y2 = unsafe_box(t)
    cv2.rectangle(img, (x1, y1), (x2, y2), UNSAFE_BODY, -1)

    x1, y1, x2, y2 = safe_box(t)
    w, h = x2 - x1, y2 - y1
    cv2.rectangle(img, (x1, y1), (x2, y2), SAFE_BODY, -1)
    # helmet: top 18% of the box, narrower than the body so green stays visible at the sides
    cv2.rectangle(img, (x1 + int(0.15 * w), y1), (x2 - int(0.15 * w), y1 + int(0.18 * h)), HELMET, -1)
    # vest: 28%-62% of the height, a little narrower than the body
    cv2.rectangle(img, (x1 + int(0.05 * w), y1 + int(0.28 * h)), (x2 - int(0.05 * w), y1 + int(0.62 * h)), VEST, -1)
    return img


def make(out="videos/synthetic.mp4"):
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    writer = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    if not writer.isOpened():
        raise SystemExit(f"Could not create {out} (no mp4v codec?)")
    for i in range(FPS * SECONDS):
        writer.write(draw_frame(i / FPS))
    writer.release()
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="videos/synthetic.mp4")
    a = ap.parse_args()
    path = make(a.out)
    cap = cv2.VideoCapture(path)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    print(f"Wrote {path}: {n} frames, {int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))}x"
          f"{int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))} at {cap.get(cv2.CAP_PROP_FPS):.0f} FPS")
    print(f"Danger zone for zones.json: {ZONE}")
