"""Compare models for finding PEOPLE and keeping their IDs, on your own video.

For each model it runs the same tracker SiteGuard uses and prints:
  - people per frame  : how many workers it finds (higher = fewer missed workers)
  - distinct IDs      : how many different IDs it hands out over the whole video
                        (closer to the real number of people = steadier IDs)
  - short IDs         : IDs that lived less than 2 seconds: usually a worker who was lost and
                        given a NEW number (fewer = steadier IDs)
  - ms per frame      : speed on this computer (detection + tracking, no PPE)

Usage (from the siteguard folder):
  python scripts/compare_people_models.py --source videos/demo.mp4
  python scripts/compare_people_models.py --source videos/demo.mp4 --models models/ppe.pt yolo11s.pt
Stock models (yolov8n.pt ... yolo11m.pt) are downloaded once, the first time.
Measured on one public crowd clip (camera looking straight down): the BIGGER models found FEWER
people there. So do not guess: run this on your own camera's video.
"""
import argparse
import os
import sys
import time

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config    # noqa: E402
import detector  # noqa: E402


def run(model_path, source, every, max_frames):
    from ultralytics import YOLO
    model = YOLO(model_path)
    people = [i for i, n in model.names.items() if detector._is_person(n)]
    if not people:
        return None
    tracker = config.TRACKER if os.path.exists(config.TRACKER) else "bytetrack.yaml"
    cap = cv2.VideoCapture(source)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    ids, counts, times, n = {}, [], [], 0         # ids: {track id: processed frames it was seen in}
    while True:
        ok, frame = cap.read()
        if not ok or (max_frames and n >= max_frames):
            break
        n += 1
        if n % every:                             # same as FRAME_SKIP in main.py
            continue
        t0 = time.time()
        b = model.track(frame, persist=True, tracker=tracker, imgsz=config.IMGSZ,
                        conf=min(config.CONF, config.TRACK_CONF), device=detector.DEVICE, verbose=False,
                        classes=people, **detector._precision_args())[0].boxes
        times.append(time.time() - t0)
        found = [] if b is None or b.id is None else b.id.cpu().numpy().astype(int).tolist()
        counts.append(len(found))
        for tid in found:
            ids[tid] = ids.get(tid, 0) + 1
    cap.release()
    if not counts:
        return None
    later = times[1:] or times                    # the first frame includes warm-up
    short = sum(1 for seen in ids.values() if seen * every / fps < 2.0)
    return sum(counts) / len(counts), len(ids), short, 1000 * sum(later) / len(later)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default=config.VIDEO_SOURCE)
    ap.add_argument("--models", nargs="+",
                    default=[m for m in (config.MODEL_PATH,) if os.path.exists(m)]
                    + ["yolov8n.pt", "yolov8s.pt", "yolo11n.pt", "yolo11s.pt", "yolo11m.pt"])
    ap.add_argument("--max-frames", type=int, default=900,
                    help="stop after this many video frames (default 900 = 30 s of video; 0 = all)")
    a = ap.parse_args()
    if not cv2.VideoCapture(a.source).isOpened():
        raise SystemExit(f"Could not open {a.source}")

    print(f"Video {a.source}, every {config.FRAME_SKIP}. frame, imgsz {config.IMGSZ}, tracker {config.TRACKER}, "
          f"device {detector.DEVICE}\n")
    print(f"{'model':<22} {'people/frame':>12} {'distinct IDs':>13} {'short IDs':>10} {'ms/frame':>9}")
    results = {}
    for path in a.models:
        r = run(path, a.source, config.FRAME_SKIP, a.max_frames)
        if r is None:
            print(f"{path:<22} (no 'person' class or no frames)")
            continue
        results[path] = r
        print(f"{path:<22} {r[0]:>12.2f} {r[1]:>13} {r[2]:>10} {r[3]:>9.0f}")
    if results:
        best = max(results, key=lambda p: (round(results[p][0], 1), -results[p][2]))
        setting = '""' if best == config.MODEL_PATH else f'"{best}"'
        print(f"\nRecommended: {best} (finds the most people; ties go to fewer short IDs)\n"
              f"Set it in config.py:  PERSON_MODEL = {setting}\n"
              "Then watch the video once: a model that finds MORE people is only better if they are real people.")
        if results[best][3] > 150:
            print(f"Note: {results[best][3]:.0f} ms per frame here is slow; the helmet/vest pass adds more. "
                  "If the live view lags, pick the next model in the list or raise FRAME_SKIP.")
