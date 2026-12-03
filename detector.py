"""Detection + tracking (owner: Vedh).

detect(frame) runs YOLOv8 with ByteTrack and returns the shared contract:
  {'persons': [(track_id, x1, y1, x2, y2)], 'helmets': [(x1, y1, x2, y2, conf)],
   'vests': [...], 'no_helmets': [...], 'no_vests': [...], 'ppe_model': bool}

- If models/ppe.pt exists it detects persons, helmets and vests (our trained model).
- Otherwise it uses stock yolov8n.pt and detects persons only (no PPE checks).
- The model is loaded the first time detect() is called (or by load_model()).
- Uses the GPU with half precision (FP16) only when CUDA is available.

Self-test:
  python detector.py --source videos/test1.mp4
  python detector.py --source 0                                  # webcam
  python detector.py --source videos/test1.mp4 --save out.mp4 --no-display
"""
import os

import config

model = None          # the YOLO model, loaded by load_model()
crop_model = None     # a second copy for the "second look" at each worker (its own predictor, so the
                      # tracker of `model` never sees the crops)
PPE_MODEL = False     # True when our trained PPE model is in use
NEG_CLASSES = False   # True when the model has "NO-helmet" / "NO-vest" classes (see config.PPE_RULE)
_load_failed = False  # so we only try (and print the error) once

try:
    import torch
    CUDA = torch.cuda.is_available()
    # Apple Silicon Macs (M1, M2, M3, ...) have a GPU too: PyTorch calls it "mps"
    MPS = (not CUDA) and config.USE_MPS and torch.backends.mps.is_available()
except Exception:                                 # noqa: BLE001
    CUDA = MPS = False
DEVICE = 0 if CUDA else ("mps" if MPS else "cpu")  # 0 = first NVIDIA GPU


def _precision_args():
    """Half precision (FP16) on the GPU only. Older Ultralytics calls it half=True,
    newer versions (8.4+) call it quantize=16 and warn about 'half' on every frame."""
    if DEVICE in ("cpu", "mps"):
        return {}                                 # CPU and Apple GPU run in full precision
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


def load_model():
    """Load the model once. Safe to call many times. Returns the model or None."""
    global model, PPE_MODEL, NEG_CLASSES, _load_failed
    if model is not None or _load_failed:
        return model
    try:
        from ultralytics import YOLO
        if os.path.exists(config.MODEL_PATH):
            model, PPE_MODEL = YOLO(config.MODEL_PATH), True
            print(f"[detector] loaded PPE model {config.MODEL_PATH}")
        else:
            print(f"[detector] {config.MODEL_PATH} not found -> using {config.FALLBACK_MODEL} (persons only)")
            model, PPE_MODEL = YOLO(config.FALLBACK_MODEL), False   # downloads the first time
    except Exception as e:                        # noqa: BLE001
        _load_failed = True
        print(f"[detector] YOLO not available ({e}). detect() will return nothing.")
        return None

    print(f"[detector] device: {'GPU (CUDA, half precision)' if CUDA else 'Apple GPU (MPS)' if MPS else 'CPU'}")
    print(f"[detector] model classes: {model.names}")
    mapped, unmapped = check_classes(model.names, PPE_MODEL)
    NEG_CLASSES = PPE_MODEL and bool({"no_helmets", "no_vests"} & set(mapped.values()))
    if PPE_MODEL:
        rule = config.PPE_RULE if config.PPE_RULE != "auto" else ("negative" if NEG_CLASSES else "absence")
        print(f"[detector] PPE rule: {rule} ("
              + ("a violation only when the model sees a bare head / missing vest)" if rule == "negative"
                 else "a violation when no helmet / vest is found on the worker)"))
        print(f"[detector] class mapping: {mapped}")
        if unmapped:
            print(f"[detector] WARNING: these classes are not in config.CLASS_MAP and will be ignored: "
                  f"{unmapped}. Add them to CLASS_MAP if they mean person/helmet/vest.")
        if "persons" not in mapped.values():
            print("[detector] WARNING: no class maps to 'persons'. Without people nothing can be checked!")
    return model


def _track(frame, tracker):
    return model.track(frame, persist=True, tracker=tracker, imgsz=config.IMGSZ,
                       conf=min(config.CONF, config.TRACK_CONF, config.ABSENCE_SEEN_CONF), device=DEVICE, verbose=False,
                       **_precision_args())[0]


def _use_cpu(error):
    global DEVICE, MPS
    print(f"[detector] Apple GPU (MPS) failed ({error}); using the CPU from now on. "
          "To skip the GPU next time, set USE_MPS = False in config.py.")
    DEVICE, MPS = "cpu", False


def detect(frame):
    """Contract:
    {'persons': [(track_id, x1, y1, x2, y2)], 'helmets': [(x1, y1, x2, y2, conf)],
     'vests': [...], 'no_helmets': [...], 'no_vests': [...], 'ppe_model': bool}"""
    load_model()
    out = {"persons": [], "helmets": [], "vests": [], "no_helmets": [], "no_vests": [], "ppe_model": PPE_MODEL,
           "neg_classes": NEG_CLASSES,
           "helmets_any": [],     # helmets down to config.ABSENCE_SEEN_CONF: any sign of a helmet (not drawn)
           "labels": [],          # every box to draw: (class name, confidence, x1, y1, x2, y2, kind)
           "person_conf": {}}     # track_id -> confidence of the person box
    if model is None:
        return out
    # Weak boxes go to the tracker too: it uses them to keep a worker's ID through frames where
    # the model is unsure. Helmet/vest boxes are filtered by config.CONF below.
    tracker = config.TRACKER if os.path.exists(config.TRACKER) else "bytetrack.yaml"
    try:
        res = _track(frame, tracker)
    except Exception as e:                        # noqa: BLE001
        if DEVICE != "mps":
            raise
        _use_cpu(e)                               # the Apple GPU failed: carry on on the CPU
        res = _track(frame, tracker)
    b = res.boxes
    if b is None or len(b) == 0:
        return out
    xyxy = b.xyxy.cpu().numpy().astype(int)
    cls = b.cls.cpu().numpy().astype(int)
    conf = b.conf.cpu().numpy()
    ids = b.id.cpu().numpy().astype(int) if b.id is not None else [None] * len(cls)
    for (x1, y1, x2, y2), c, p, tid in zip(xyxy, cls, conf, ids):
        name = str(model.names[int(c)])
        key = _key(name)
        box = (int(x1), int(y1), int(x2), int(y2))
        if key == "persons":
            if tid is not None:                   # the tracker has not confirmed it yet
                out["persons"].append((int(tid), *box))
                out["person_conf"][int(tid)] = float(p)
            continue
        negative = key in ("no_helmets", "no_vests") or name.lower().startswith("no-")
        if key == "helmets" and p >= config.ABSENCE_SEEN_CONF:
            out["helmets_any"].append((*box, float(p)))
        if p < (config.NO_PPE_CONF if negative else config.CONF):
            continue
        if key:
            out[key].append((*box, float(p)))
        if key or config.SHOW_ALL_CLASSES:        # e.g. Mask, Safety-Cone, Machinery: drawn only
            out["labels"].append((name, float(p), *box, "bad" if negative else "good"))
    if PPE_MODEL and config.PPE_CROP_PASS and out["persons"]:
        try:
            second_look(frame, out)
        except Exception as e:                    # noqa: BLE001  never lose the frame over it
            print(f"[detector] second look failed: {e}")
    return out


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def crop_box(person, width, height):
    """The part of the frame to look at again for one worker: the person box with a margin."""
    x1, y1, x2, y2 = person
    w, h = x2 - x1, y2 - y1
    return (int(max(0, x1 - 0.15 * w)), int(max(0, y1 - 0.10 * h)),
            int(min(width, x2 + 0.15 * w)), int(min(height, y2 + 0.05 * h)))


def second_look(frame, out):
    """Zoom in on each worker: run the model again on a crop around every person, enlarged to
    config.CROP_IMGSZ. On a wide frame a far-away worker's head is only a few pixels after the
    frame is shrunk to IMGSZ, too small to tell a helmet from a bare head; in the crop it is big.
    Helmet / vest boxes found this way are added to `out` (in frame coordinates)."""
    global crop_model
    if crop_model is None:
        from ultralytics import YOLO
        crop_model = YOLO(config.MODEL_PATH)
    height, width = frame.shape[:2]
    people = sorted(out["persons"], key=lambda p: p[4] - p[2], reverse=True)[:config.CROP_MAX_PEOPLE]
    boxes = [crop_box(p[1:], width, height) for p in people if p[4] - p[2] >= config.MIN_PERSON_HEIGHT]
    boxes = [b for b in boxes if b[2] - b[0] >= 8 and b[3] - b[1] >= 8]
    if not boxes:
        return
    crops = [frame[y1:y2, x1:x2] for x1, y1, x2, y2 in boxes]
    results = crop_model.predict(crops, imgsz=config.CROP_IMGSZ,
                                 conf=min(config.CONF, config.CROP_NO_PPE_CONF, config.ABSENCE_SEEN_CONF),
                                 device=DEVICE, verbose=False, **_precision_args())
    for r, (ox, oy, _, _) in zip(results, boxes):
        b = r.boxes
        if b is None or len(b) == 0:
            continue
        for (x1, y1, x2, y2), c, p in zip(b.xyxy.cpu().numpy(), b.cls.cpu().numpy(), b.conf.cpu().numpy()):
            name = str(crop_model.names[int(c)])
            key = _key(name)
            if key not in ("helmets", "vests", "no_helmets", "no_vests"):
                continue
            negative = key in ("no_helmets", "no_vests")
            box = (int(x1 + ox), int(y1 + oy), int(x2 + ox), int(y2 + oy))
            if key == "helmets" and p >= config.ABSENCE_SEEN_CONF:
                out["helmets_any"].append((*box, float(p)))
            if p < (config.CROP_NO_PPE_CONF if negative else config.CONF):
                continue
            same = [i for i, o in enumerate(out[key]) if _iou(o[:4], box) > 0.5]
            if same:                              # already found on the whole frame: keep the surer one
                i = same[0]
                if p > out[key][i][4]:
                    out[key][i] = (*out[key][i][:4], float(p))
                continue
            out[key].append((*box, float(p)))
            out["labels"].append((name, float(p), *box, "bad" if negative else "good"))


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
