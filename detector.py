"""Detection + tracking (owner: Vedh).

STARTER VERSION: works now so the team can test.
- If models/ppe.pt exists, it detects persons, helmets and vests.
- Otherwise it uses stock yolov8n.pt and detects persons only (no PPE checks).
Vedh: improve this file (GPU, class names, testing) but keep detect()'s output format.
"""
import os

import config

model = None
PPE_MODEL = False
try:
    from ultralytics import YOLO
    if os.path.exists(config.MODEL_PATH):
        model = YOLO(config.MODEL_PATH)
        PPE_MODEL = True
    else:
        print(f"[detector] {config.MODEL_PATH} not found -> using {config.FALLBACK_MODEL} (persons only)")
        model = YOLO(config.FALLBACK_MODEL)      # downloads automatically the first time
    print("[detector] model classes:", model.names)
except Exception as e:                            # noqa: BLE001
    print(f"[detector] YOLO not available ({e}). detect() will return nothing.")

try:
    import torch
    DEVICE = 0 if torch.cuda.is_available() else "cpu"
except Exception:                                 # noqa: BLE001
    DEVICE = "cpu"


def _key(class_name):
    name = class_name.lower().strip()
    if not PPE_MODEL:
        return "persons" if name == "person" else None
    return config.CLASS_MAP.get(name)


def detect(frame):
    """Contract:
    {'persons': [(track_id, x1, y1, x2, y2)], 'helmets': [(x1, y1, x2, y2, conf)],
     'vests': [...], 'no_helmets': [...], 'no_vests': [...], 'ppe_model': bool}"""
    out = {"persons": [], "helmets": [], "vests": [], "no_helmets": [], "no_vests": [], "ppe_model": PPE_MODEL}
    if model is None:
        return out
    res = model.track(frame, persist=True, tracker="bytetrack.yaml", imgsz=config.IMGSZ,
                      conf=config.CONF, device=DEVICE, half=(DEVICE != "cpu"), verbose=False)[0]
    b = res.boxes
    if b is None or len(b) == 0:
        return out
    xyxy = b.xyxy.cpu().numpy().astype(int)
    cls = b.cls.cpu().numpy().astype(int)
    conf = b.conf.cpu().numpy()
    ids = b.id.cpu().numpy().astype(int) if b.id is not None else [None] * len(cls)
    for (x1, y1, x2, y2), c, p, tid in zip(xyxy, cls, conf, ids):
        key = _key(model.names[int(c)])
        if key == "persons":
            if tid is not None:
                out["persons"].append((int(tid), int(x1), int(y1), int(x2), int(y2)))
        elif key:
            out[key].append((int(x1), int(y1), int(x2), int(y2), float(p)))
    return out


if __name__ == "__main__":
    import argparse
    import time
    import cv2
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=config.VIDEO_SOURCE)
    a = ap.parse_args()
    cap = cv2.VideoCapture(int(a.source) if str(a.source).isdigit() else a.source)
    n, t0 = 0, time.time()
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        d = detect(frame)
        if n < 3:
            print(d)
        for tid, x1, y1, x2, y2 in d["persons"]:
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 200, 0), 2)
            cv2.putText(frame, f"ID {tid}", (x1, y1 - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 0), 2)
        for k, col in (("helmets", (255, 200, 0)), ("vests", (0, 160, 255)), ("no_helmets", (0, 0, 255))):
            for x1, y1, x2, y2, _ in d[k]:
                cv2.rectangle(frame, (x1, y1), (x2, y2), col, 1)
        n += 1
        cv2.putText(frame, f"{n / (time.time() - t0):.1f} FPS", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.imshow("detector test (q to quit)", frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break
