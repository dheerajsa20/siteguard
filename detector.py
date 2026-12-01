"""Detection + tracking (owner: Vedh).

detect(frame) returns the shared contract:
  {'persons': [(track_id, x1, y1, x2, y2)], 'helmets': [(x1, y1, x2, y2, conf)],
   'vests': [...], 'no_helmets': [...], 'no_vests': [...], 'ppe_model': bool}

- PEOPLE: a stock COCO model (config.PERSON_MODEL, e.g. yolo11s.pt) + the BoT-SORT tracker (IDs).
- HELMETS / VESTS: our trained models/ppe.pt, run on each worker's enlarged crop.
- Without models/ppe.pt it finds people only (no PPE checks).
- The model is loaded the first time detect() is called (or by load_model()).
- Uses the GPU with half precision (FP16) only when CUDA is available.

Self-test:
  python detector.py --source videos/test1.mp4
  python detector.py --source 0                                  # webcam
  python detector.py --source videos/test1.mp4 --save out.mp4 --no-display
"""
import os

import config

model = None          # the PEOPLE model (with the tracker), loaded by load_model()
crop_model = None     # the PPE model (helmets/vests), never used with the tracker
PPE_MODEL = False     # True when our trained PPE model is in use
_load_failed = False  # so we only try (and print the error) once

try:
    import torch
    CUDA = torch.cuda.is_available()
except Exception:                                 # noqa: BLE001
    CUDA = False
# Apple Silicon Macs (M1/M2/M3...) have a GPU too: PyTorch calls it "mps"
try:
    import torch
    MPS = (not CUDA) and torch.backends.mps.is_available()
except Exception:                                 # noqa: BLE001
    MPS = False
DEVICE = 0 if CUDA else ("mps" if MPS else "cpu")  # 0 = first NVIDIA GPU


def _precision_args():
    """Half precision (FP16) on the GPU only. Older Ultralytics calls it half=True,
    newer versions (8.4+) call it quantize=16 and warn about 'half' on every frame."""
    if DEVICE in ("cpu", "mps"):
        return {}                                 # CPU and Apple GPU run in full precision (safest)
    try:
        from ultralytics.cfg import DEFAULT_CFG_DICT
        if "quantize" in DEFAULT_CFG_DICT:
            return {"quantize": 16}
    except Exception:                             # noqa: BLE001
        pass
    return {"half": True}


def check_classes(names, ppe_model):
    """Compare the model's class names with config.CLASS_MAP.
    Returns (mapped, unmapped): mapped is {class name: contract key}."""
    mapped, unmapped = {}, []
    for name in names.values():
        key = _key(name, ppe_model)
        if key:
            mapped[name] = key
        else:
            unmapped.append(name)
    return mapped, unmapped


def _key(class_name, ppe_model=None):
    """Our class name -> contract key ('persons', 'helmets', ...) or None to ignore it."""
    ppe_model = PPE_MODEL if ppe_model is None else ppe_model
    name = class_name.lower().strip()
    if not ppe_model:                             # stock COCO model: only people matter
        return "persons" if name == "person" else None
    return config.CLASS_MAP.get(name)


def _is_person(class_name):
    """True if this class of the PEOPLE model means a person (COCO 'person', or ppe.pt's 'Person')."""
    return config.CLASS_MAP.get(class_name.lower().strip()) == "persons"


def load_model():
    """Load the model once. Safe to call many times. Returns the model or None."""
    global model, PPE_MODEL, _load_failed
    if model is not None or _load_failed:
        return model
    try:
        from ultralytics import YOLO
    except Exception as e:                        # noqa: BLE001
        _load_failed = True
        print(f"[detector] YOLO not available ({e}). detect() will return nothing.")
        return None
    PPE_MODEL = os.path.exists(config.MODEL_PATH)
    if not PPE_MODEL:
        print(f"[detector] {config.MODEL_PATH} not found -> people only, no helmet/vest checks")

    # 1) the PEOPLE model: it finds workers and the tracker gives them IDs
    if config.PERSON_MODEL:
        try:
            model = YOLO(config.PERSON_MODEL)     # downloads the first time
            print(f"[detector] people + IDs: {config.PERSON_MODEL}")
        except Exception as e:                    # noqa: BLE001  e.g. first run without internet
            print(f"[detector] could not load {config.PERSON_MODEL} ({e}) -> finding people with "
                  f"{config.MODEL_PATH if PPE_MODEL else config.FALLBACK_MODEL} instead")
    if model is None:
        try:
            model = YOLO(config.MODEL_PATH if PPE_MODEL else config.FALLBACK_MODEL)
            print(f"[detector] people + IDs: {config.MODEL_PATH if PPE_MODEL else config.FALLBACK_MODEL}")
        except Exception as e:                    # noqa: BLE001
            _load_failed = True
            print(f"[detector] no YOLO model could be loaded ({e}). detect() will return nothing.")
            return None
    if not person_classes():
        print("[detector] WARNING: the people model has no 'person' class. Without people nothing can be checked!")

    # 2) the PPE model (ppe.pt): helmets and vests on each worker's crop
    if PPE_MODEL:
        m = _ppe_model()
        print(f"[detector] helmets + vests: {config.MODEL_PATH}, classes {m.names}")
        mapped, unmapped = check_classes(m.names, True)
        print(f"[detector] class mapping: {mapped}")
        if unmapped:
            print(f"[detector] WARNING: these classes are not in config.CLASS_MAP and will be ignored: "
                  f"{unmapped}. Add them to CLASS_MAP if they mean person/helmet/vest.")
    print(f"[detector] device: {'GPU (CUDA, half precision)' if CUDA else 'Apple GPU (MPS)' if MPS else 'CPU'}")
    return model


# ------------------------------------------------------------------ second look at each worker
PPE_KEYS = ("helmets", "vests", "no_helmets", "no_vests")


def crop_window(box, frame_shape, pad=None):
    """The area around a worker box to cut out (with a margin), clipped to the frame."""
    pad = config.CROP_PAD if pad is None else pad
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    fh, fw = frame_shape[:2]
    return (max(0, int(x1 - pad * w)), max(0, int(y1 - pad * h)),
            min(fw, int(x2 + pad * w)), min(fh, int(y2 + 0.5 * pad * h)))


def to_frame(box, ox, oy, scale):
    """A box found in an enlarged crop -> the same box in frame pixels."""
    x1, y1, x2, y2 = box
    return (int(ox + x1 / scale), int(oy + y1 / scale), int(ox + x2 / scale), int(oy + y2 / scale))


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def merge_boxes(boxes, iou=0.5):
    """Remove duplicates (the same helmet found in the frame and in a crop): keep the most confident."""
    kept = []
    for b in sorted(boxes, key=lambda b: -b[4]):
        if all(_iou(b, k) < iou for k in kept):
            kept.append(b)
    return kept


def refine_with_crops(frame, out):
    """Two-stage detection: cut out each worker, enlarge it and look for helmets/vests on the crop
    (untracked, so nothing is dropped). Adds what it finds to `out` (same format), de-duplicated."""
    if not (PPE_MODEL and config.PPE_CROP_PASS and out["persons"]):
        return out
    import cv2
    m = crop_model if crop_model is not None else _ppe_model()
    # every worker big enough to judge, closest (largest) first: they are the ones that can be judged
    people = [p for p in out["persons"] if config.MIN_PERSON_HEIGHT * 0.8 <= p[4] - p[2] < config.CROP_MAX_H]
    people = sorted(people, key=lambda p: p[2] - p[4])[:config.CROP_MAX_PER_FRAME]
    crops, places = [], []
    for _, *box in people:
        x1, y1, x2, y2 = crop_window(box, frame.shape)
        if x2 - x1 < 8 or y2 - y1 < 8:
            continue
        scale = config.CROP_SIZE / max(y2 - y1, x2 - x1)
        crops.append(cv2.resize(frame[y1:y2, x1:x2], None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR))
        places.append((x1, y1, scale))
    if not crops:
        return out
    results = m.predict(crops, imgsz=config.CROP_SIZE, conf=config.CROP_CONF, device=DEVICE,
                        verbose=False, **_precision_args())
    found = {k: list(out[k]) for k in PPE_KEYS}
    _add_ppe(results, places, found)
    for k in PPE_KEYS:
        out[k] = merge_boxes(found[k])
    return out


def detect(frame):
    """Contract:
    {'persons': [(track_id, x1, y1, x2, y2)], 'helmets': [(x1, y1, x2, y2, conf)],
     'vests': [...], 'no_helmets': [...], 'no_vests': [...], 'ppe_model': bool}"""
    load_model()
    out = {"persons": [], "helmets": [], "vests": [], "no_helmets": [], "no_vests": [], "ppe_model": PPE_MODEL}
    if model is None:
        return out
    # The tracker follows PEOPLE ONLY. A tracker outputs only confirmed tracks (seen twice and
    # confident enough to start one), so helmets and vests sent through it were silently dropped.
    # Helmets and vests come from refine_with_crops() below instead: a plain detection on each
    # worker's enlarged crop, nothing filtered by the tracker. Weak person boxes still reach the
    # tracker so a worker keeps the same ID through uncertain frames.
    tracker = config.TRACKER if os.path.exists(config.TRACKER) else "bytetrack.yaml"
    res = model.track(frame, persist=True, tracker=tracker, imgsz=config.IMGSZ,
                      conf=min(config.CONF, config.TRACK_CONF), device=DEVICE, verbose=False,
                      classes=person_classes(), **_precision_args())[0]
    b = res.boxes
    if b is None or len(b) == 0:
        return out
    xyxy = b.xyxy.cpu().numpy().astype(int)
    cls = b.cls.cpu().numpy().astype(int)
    conf = b.conf.cpu().numpy()
    ids = b.id.cpu().numpy().astype(int) if b.id is not None else [None] * len(cls)
    for (x1, y1, x2, y2), c, p, tid in zip(xyxy, cls, conf, ids):
        if _is_person(model.names[int(c)]) and tid is not None:   # None: not confirmed by the tracker yet
            out["persons"].append((int(tid), int(x1), int(y1), int(x2), int(y2)))
    try:
        if config.PPE_CROP_PASS:
            refine_with_crops(frame, out)          # helmets/vests from each worker's enlarged crop
        else:
            full_frame_ppe(frame, out)             # helmets/vests from one untracked full-frame pass
    except Exception as e:  # noqa: BLE001  never lose the frame because of PPE detection
        print(f"[detector] PPE detection skipped: {e}")
    return out


def person_classes():
    """Class numbers that mean 'person' in the loaded model (the tracker follows only these)."""
    return [i for i, n in model.names.items() if _is_person(n)] or None


def _ppe_model():
    """The PPE model (helmets/vests) for untracked detection. A separate object from the people
    model, which keeps the tracker's state and must not see other images."""
    global crop_model
    if crop_model is None:
        from ultralytics import YOLO
        crop_model = YOLO(config.MODEL_PATH)
    return crop_model


def _add_ppe(results, places, found):
    for res, (ox, oy, scale) in zip(results, places):
        b = res.boxes
        if b is None or len(b) == 0:
            continue
        for xyxy, c, p in zip(b.xyxy.cpu().numpy(), b.cls.cpu().numpy().astype(int), b.conf.cpu().numpy()):
            key = _key(crop_model.names[int(c)])
            if key in PPE_KEYS:
                found[key].append(to_frame(xyxy, ox, oy, scale) + (float(p),))


def full_frame_ppe(frame, out):
    """PPE_CROP_PASS = False: helmets/vests from one untracked pass over the whole frame (faster)."""
    if not PPE_MODEL:
        return out
    m = _ppe_model()
    res = m.predict(frame, imgsz=config.IMGSZ, conf=config.CONF, device=DEVICE, verbose=False,
                    **_precision_args())
    found = {k: list(out[k]) for k in PPE_KEYS}
    _add_ppe(res, [(0, 0, 1.0)], found)
    for k in PPE_KEYS:
        out[k] = merge_boxes(found[k])
    return out


def draw_detections(frame, d):
    """Draw the boxes from detect() on the frame (used by the self-test)."""
    import cv2
    for tid, x1, y1, x2, y2 in d["persons"]:
        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 200, 0), 2)
        cv2.putText(frame, f"ID {tid}", (x1, max(15, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 0), 2)
    colours = {"helmets": (255, 200, 0), "vests": (0, 160, 255), "no_helmets": (0, 0, 255), "no_vests": (0, 0, 180)}
    for k, col in colours.items():
        for x1, y1, x2, y2, _ in d[k]:
            cv2.rectangle(frame, (x1, y1), (x2, y2), col, 1)
    return frame


if __name__ == "__main__":
    import argparse
    import time

    import cv2

    ap = argparse.ArgumentParser(description="Detector self-test")
    ap.add_argument("--source", default=config.VIDEO_SOURCE, help="video file, or 0 for webcam")
    ap.add_argument("--save", help="write the annotated video to this .mp4 file")
    ap.add_argument("--no-display", action="store_true", help="do not open a window")
    ap.add_argument("--max-frames", type=int, default=0, help="stop after this many frames (0 = all)")
    a = ap.parse_args()

    cap = cv2.VideoCapture(int(a.source) if str(a.source).isdigit() else a.source)
    if not cap.isOpened():
        raise SystemExit(f"Could not open {a.source}")
    load_model()
    writer = None
    n, total_detect, fps = 0, 0.0, 0.0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t0 = time.time()
        d = detect(frame)
        dt = time.time() - t0
        if n > 0:                                 # the first frame includes warm-up, skip it
            total_detect += dt
        fps = 1.0 / max(dt, 1e-6) if fps == 0 else 0.9 * fps + 0.1 / max(dt, 1e-6)
        if n < 3:
            print(d)
        n += 1
        draw_detections(frame, d)
        cv2.putText(frame, f"{fps:.1f} FPS (detect only)", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        if a.save:
            if writer is None:
                h, w = frame.shape[:2]
                src_fps = cap.get(cv2.CAP_PROP_FPS) or 25
                writer = cv2.VideoWriter(a.save, cv2.VideoWriter_fourcc(*"mp4v"), src_fps, (w, h))
            writer.write(frame)
        if not a.no_display:
            cv2.imshow("detector test (q to quit)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
        if a.max_frames and n >= a.max_frames:
            break
    cap.release()
    if writer:
        writer.release()
        print(f"Saved annotated video to {a.save}")
    cv2.destroyAllWindows()
    if n > 1:
        print(f"{n} frames, average detect() time {1000 * total_detect / (n - 1):.1f} ms "
              f"= {(n - 1) / max(total_detect, 1e-6):.1f} FPS (imgsz {config.IMGSZ}, "
              f"{'GPU' if CUDA else 'CPU'})")
