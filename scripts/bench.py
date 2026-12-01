"""Measure the real speed of detector.detect() on a video.

Runs detect() at image size 480 and 640, on the CPU and (if CUDA is
available) on the GPU, and prints the average time per frame and FPS.

Usage:
  python scripts/bench.py --source videos/test1.mp4
  python scripts/bench.py --source videos/test1.mp4 --frames 200 --sizes 320 480 640

Note: this measures detect() only (YOLO + tracking). The full main.py loop
also draws boxes and runs rules, so it is a little slower.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402

import config    # noqa: E402
import detector  # noqa: E402


def read_frames(source, n):
    """Read up to n frames into memory so disk speed does not affect the result."""
    cap = cv2.VideoCapture(source)
    frames = []
    while len(frames) < n:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    cap.release()
    if not frames:
        raise SystemExit(f"Could not read frames from {source}")
    return frames


def bench(frames, imgsz, device, warmup=5):
    """Return (ms per frame, FPS) for detect() over the frames."""
    config.IMGSZ = imgsz
    detector.DEVICE = device
    if detector.model is not None and hasattr(detector.model, "predictor") and detector.model.predictor:
        detector.model.predictor = None          # rebuild the predictor for the new size/device
    for f in frames[:warmup]:                    # warm-up: first calls are always slow
        detector.detect(f)
    t0 = time.perf_counter()
    for f in frames:
        detector.detect(f)
    secs = time.perf_counter() - t0
    return 1000 * secs / len(frames), len(frames) / secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=config.VIDEO_SOURCE)
    ap.add_argument("--frames", type=int, default=100, help="frames to time per setting")
    ap.add_argument("--sizes", type=int, nargs="+", default=[480, 640])
    a = ap.parse_args()

    frames = read_frames(a.source, a.frames)
    h, w = frames[0].shape[:2]
    if detector.load_model() is None:
        raise SystemExit("No YOLO model could be loaded.")
    devices = [("CPU", "cpu")] + ([("GPU", 0)] if detector.CUDA else [])
    if not detector.CUDA:
        print("CUDA not available: GPU rows skipped.")

    print(f"\nVideo {a.source}: {len(frames)} frames of {w}x{h}, model "
          f"{config.PERSON_MODEL or (config.MODEL_PATH if detector.PPE_MODEL else config.FALLBACK_MODEL)} (people)")
    print(f"{'device':<6} {'imgsz':>5} {'ms/frame':>9} {'FPS':>7}")
    for name, dev in devices:
        for size in a.sizes:
            ms, fps = bench(frames, size, dev)
            print(f"{name:<6} {size:>5} {ms:>9.1f} {fps:>7.1f}")
    print("\nWith FRAME_SKIP = N in config.py, main.py runs detection on every Nth frame only.")


if __name__ == "__main__":
    main()
