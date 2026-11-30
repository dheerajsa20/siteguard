"""A stand-in for detector.detect() used by the tests.

It looks at the real video frame and finds the coloured rectangles drawn by
scripts/make_test_video.py (blue = unsafe worker 1, green = safe worker 2,
yellow = helmet, orange = vest). It returns exactly the same format as
detector.detect(), so main.py, rules.py and alerts.py run their real code.
"""
import cv2
import numpy as np

# HSV ranges (OpenCV hue is 0-180). Wide enough to survive MP4 compression.
RANGES = {
    "blue":   ((110, 150, 150), (130, 255, 255)),
    "green":  ((50, 150, 150), (70, 255, 255)),
    "yellow": ((25, 150, 150), (35, 255, 255)),
    "orange": ((10, 150, 150), (20, 255, 255)),
}
MIN_AREA = 400          # ignore compression noise smaller than this (pixels)


def _boxes(hsv, colour):
    lo, hi = RANGES[colour]
    mask = cv2.inRange(hsv, np.array(lo), np.array(hi))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w * h >= MIN_AREA:
            out.append((x, y, x + w, y + h))
    return out


def detect(frame):
    """Same contract as detector.detect()."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    persons = []
    for track_id, colour in ((1, "blue"), (2, "green")):
        boxes = _boxes(hsv, colour)
        if boxes:                                    # one worker per colour: merge the pieces
            x1 = min(b[0] for b in boxes)
            y1 = min(b[1] for b in boxes)
            x2 = max(b[2] for b in boxes)
            y2 = max(b[3] for b in boxes)
            persons.append((track_id, x1, y1, x2, y2))
    helmets = [b + (0.9,) for b in _boxes(hsv, "yellow")]
    vests = [b + (0.9,) for b in _boxes(hsv, "orange")]
    return {"persons": persons, "helmets": helmets, "vests": vests,
            "no_helmets": [], "no_vests": [], "ppe_model": True}
