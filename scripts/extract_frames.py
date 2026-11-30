"""Save frames from our own videos for labelling extra training data.

Takes every Nth frame from each video in videos/ and saves it to frames/,
skipping frames that look almost the same as the last saved one (a still
camera with nothing moving gives many duplicate frames).

Usage:
  python scripts/extract_frames.py                     # every 15th frame
  python scripts/extract_frames.py --every 30 --threshold 6 --out frames

Then upload the frames/ folder to Roboflow and label them.
"""
import argparse
import glob
import os

import cv2
import numpy as np

VIDEO_TYPES = (".mp4", ".avi", ".mov", ".mkv", ".m4v")


def small_gray(frame):
    """A tiny greyscale copy used to compare frames quickly."""
    return cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36)).astype(np.float32)


def difference(a, b):
    """Average pixel difference (0-255) between two small greyscale frames."""
    return float(np.mean(np.abs(a - b)))


def extract(video, out_dir, every=15, threshold=8.0):
    """Save frames of one video. Returns (saved, skipped_as_duplicate)."""
    cap = cv2.VideoCapture(video)
    name = os.path.splitext(os.path.basename(video))[0]
    last, idx, saved, skipped = None, 0, 0, 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % every == 0:
            g = small_gray(frame)
            if last is not None and difference(g, last) < threshold:
                skipped += 1
            else:
                cv2.imwrite(os.path.join(out_dir, f"{name}_{idx:06d}.jpg"), frame)
                last = g
                saved += 1
        idx += 1
    cap.release()
    return saved, skipped


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--videos", default="videos", help="folder with the videos")
    ap.add_argument("--out", default="frames", help="folder to save frames to")
    ap.add_argument("--every", type=int, default=15, help="take every Nth frame")
    ap.add_argument("--threshold", type=float, default=8.0,
                    help="skip a frame if it differs from the last saved one by less than this (0-255)")
    a = ap.parse_args(argv)

    videos = sorted(f for f in glob.glob(os.path.join(a.videos, "*")) if f.lower().endswith(VIDEO_TYPES))
    if not videos:
        print(f"No videos found in {a.videos}/")
        return 0
    os.makedirs(a.out, exist_ok=True)
    total = 0
    for v in videos:
        saved, skipped = extract(v, a.out, a.every, a.threshold)
        total += saved
        print(f"{v}: saved {saved}, skipped {skipped} near-duplicates")
    print(f"Done: {total} frames in {a.out}/")
    return total


if __name__ == "__main__":
    main()
