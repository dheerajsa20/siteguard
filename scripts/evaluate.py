"""Evaluate a trained YOLO model class by class, not only by mAP50.

Prints four tables for the chosen split (use the TEST split: images the model never saw):
  1. Per class: precision, recall, F1, mAP50, mAP50-95 (Ultralytics' model.val()).
     Precision/recall here are at the confidence that gives the best F1, chosen by Ultralytics.
  2. Per class AT SITEGUARD'S OWN THRESHOLD (--conf, default config.CROP_CONF):
     true positives, false positives, missed objects, precision, recall, F1. These are the numbers
     that matter for alerts, because SiteGuard ignores boxes below that confidence.
  3. Recall by object size (tiny / small / medium / large): are the misses the small, far-away ones?
  4. Confusion, at the same threshold: what each real object was detected as ("missed" = nothing
     found there), and what was detected where nothing was labelled (false detections).

Usage:
  python scripts/evaluate.py --data path/to/data.yaml --split test
  python scripts/evaluate.py --model models/ppe.pt --data path/to/data.yaml --split test --conf 0.3
--data is the data.yaml that comes with the Roboflow download (YOLOv8 format).
"""
import argparse
import glob
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audit_dataset as ds  # noqa: E402  (reading labels, box sizes)

try:                                              # inside the SiteGuard project
    import config  # noqa: E402
    DEFAULT_MODEL, DEFAULT_CONF = config.MODEL_PATH, config.CROP_CONF
except (ImportError, AttributeError):             # copied into a notebook on its own
    DEFAULT_MODEL, DEFAULT_CONF = "best.pt", 0.30

SIZES = ["tiny <16px", "small 16-32px", "medium 32-96px", "large >=96px"]


# ------------------------------------------------------------------ 1. Ultralytics' table
def results_table(metrics, names):
    """Turn the result of model.val() into a list of rows:
    (class, precision, recall, mAP50, mAP50-95). The last row is 'all'."""
    box = metrics.box
    rows = []
    for i, c in enumerate(box.ap_class_index):
        rows.append((names[int(c)], float(box.p[i]), float(box.r[i]), float(box.ap50[i]), float(box.ap[i])))
    rows.append(("all", float(box.mp), float(box.mr), float(box.map50), float(box.map)))
    return rows


def f1(p, r):
    return 2 * p * r / (p + r) if p + r > 0 else 0.0


def print_table(rows):
    print(f"\n{'class':<20} {'precision':>9} {'recall':>7} {'F1':>6} {'mAP50':>7} {'mAP50-95':>9}")
    print("-" * 63)
    for name, p, r, m50, m in rows:
        if name == "all":
            print("-" * 63)
        print(f"{name:<20} {p:>9.3f} {r:>7.3f} {f1(p, r):>6.3f} {m50:>7.3f} {m:>9.3f}")


# ------------------------------------------------------------------ 2 + 3. our own matching
def match_image(preds, truths, iou_needed=0.5):
    """preds [(cls, conf, box)], truths [(cls, box)] (boxes x1,y1,x2,y2 in pixels).
    Greedy matching per class, most confident prediction first.
    Returns (tp {cls: n}, fp {cls: n}, found [True/False for each truth],
             confusion {(real, detected as): n}) where real / detected as can be "background"
             (a false detection) and detected as can be "missed"."""
    tp, fp, confusion = Counter(), Counter(), Counter()
    found = [False] * len(truths)
    used = [False] * len(preds)
    order = sorted(range(len(preds)), key=lambda k: -preds[k][1])
    for k in order:                               # 1) same class: correct detections
        c, _, box = preds[k]
        best, best_iou = None, iou_needed
        for i, (tc, tbox) in enumerate(truths):
            if tc == c and not found[i]:
                v = ds.iou(box, tbox)
                if v >= best_iou:
                    best, best_iou = i, v
        if best is None:
            fp[c] += 1
        else:
            tp[c] += 1
            found[best], used[k] = True, True
            confusion[(c, c)] += 1
    for i, (tc, tbox) in enumerate(truths):      # 2) not found: detected as another class, or missed
        if found[i]:
            continue
        other = [k for k in order if not used[k] and ds.iou(preds[k][2], tbox) >= iou_needed]
        if other:
            used[other[0]] = True
            confusion[(tc, preds[other[0]][0])] += 1
        else:
            confusion[(tc, "missed")] += 1
    for k in order:                               # 3) detections where nothing was labelled
        if not used[k]:
            confusion[("background", preds[k][0])] += 1
    return tp, fp, found, confusion


def at_threshold(model, image_dir, names, conf, imgsz=640):
    """Run the model on every image of the split at SiteGuard's confidence and count, per class,
    true positives, false positives and misses, plus recall per object size."""
    images = sorted(p for p in glob.glob(os.path.join(image_dir, "*")) if p.lower().endswith(ds.IMAGE_EXT))
    tp, fp, fn, confusion = Counter(), Counter(), Counter(), Counter()
    size_total, size_found = defaultdict(Counter), defaultdict(Counter)
    for path in images:
        res = model.predict(path, imgsz=imgsz, conf=conf, verbose=False)[0]
        H, W = res.orig_shape
        scale = imgsz / max(H, W)
        boxes, _ = ds.read_labels(ds.label_path(path), len(names))
        truths = []
        for b in boxes:
            x1, y1, x2, y2 = ds.to_xyxy(b)
            truths.append((b[0], (x1 * W, y1 * H, x2 * W, y2 * H)))
        preds = []
        if res.boxes is not None:
            for xyxy, c, p in zip(res.boxes.xyxy.cpu().numpy(), res.boxes.cls.cpu().numpy(),
                                  res.boxes.conf.cpu().numpy()):
                preds.append((int(c), float(p), tuple(float(v) for v in xyxy)))
        t, f, found, conf_pairs = match_image(preds, truths)
        tp.update(t)
        fp.update(f)
        confusion.update(conf_pairs)
        for (c, box), ok in zip(truths, found):
            bucket = ds.size_bucket(max(box[2] - box[0], box[3] - box[1]) * scale)
            size_total[c][bucket] += 1
            if ok:
                size_found[c][bucket] += 1
            else:
                fn[c] += 1
    return tp, fp, fn, size_total, size_found, confusion, len(images)


def print_threshold_tables(names, conf, tp, fp, fn, size_total, size_found):
    print(f"\n=== At SiteGuard's threshold: confidence >= {conf} (IoU >= 0.5) ===")
    print(f"{'class':<20} {'correct':>8} {'false':>6} {'missed':>7} {'precision':>10} {'recall':>7} {'F1':>6}")
    for c, n in names.items():
        if tp[c] + fp[c] + fn[c] == 0:
            continue
        p = tp[c] / (tp[c] + fp[c]) if tp[c] + fp[c] else 0.0
        r = tp[c] / (tp[c] + fn[c]) if tp[c] + fn[c] else 0.0
        print(f"{n:<20} {tp[c]:>8} {fp[c]:>6} {fn[c]:>7} {p:>10.3f} {r:>7.3f} {f1(p, r):>6.3f}")

    print("\n=== Recall by object size (found / labelled) ===")
    print(f"{'class':<20}" + "".join(f"{s:>17}" for s in SIZES))
    for c, n in names.items():
        if sum(size_total[c].values()):
            cells = []
            for s in SIZES:
                tot = size_total[c][s]
                cells.append(f"{size_found[c][s]:>4}/{tot:<4} {100 * size_found[c][s] / tot:>4.0f}%" if tot
                             else f"{'-':>16}")
            print(f"{n:<20}" + "".join(f"{x:>17}" for x in cells))


# ------------------------------------------------------------------ 4. confusion
def confusion_rows(confusion, names):
    """{(real, detected as): n} -> {real name: [(detected as name, n), ...] most common first}."""
    def name(x):
        return names.get(x, x) if isinstance(x, int) else x
    rows = defaultdict(list)
    for (real, det), n in confusion.items():
        rows[real].append((name(det), n))
    order = [c for c in names if c in rows] + (["background"] if "background" in rows else [])
    return {("background (nothing labelled)" if r == "background" else name(r)):
            sorted(rows[r], key=lambda x: -x[1]) for r in order}


def print_confusion(confusion, names, conf):
    print(f"\n=== Confusion at confidence >= {conf}: what each REAL object was detected as ===")
    for real, row in confusion_rows(confusion, names).items():
        total = sum(n for _, n in row)
        parts = ", ".join(f"{det} {n} ({100 * n / total:.0f}%)" for det, n in row[:4])
        print(f"{real:<30} {parts}")
    print("Read it like this: 'NO-Hardhat: Hardhat 20%' = one in five bare heads was called a helmet "
          "(a missed violation). 'background (nothing labelled): NO-Hardhat 12' = 12 no-helmet boxes where "
          "nothing was labelled (possible false alarms, or a label missing in the dataset).")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--data", required=True, help="path to the dataset's data.yaml")
    ap.add_argument("--split", default="test", choices=["val", "test"])
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float, default=DEFAULT_CONF, help="SiteGuard's confidence threshold")
    a = ap.parse_args()

    if not os.path.exists(a.model):
        raise SystemExit(f"Model {a.model} not found. Train it with notebooks/train_ppe.ipynb first.")
    from ultralytics import YOLO
    model = YOLO(a.model)
    names, splits = ds.read_data_yaml(a.data)
    if a.split not in splits:
        raise SystemExit(f"The dataset has no '{a.split}' split (found: {list(splits)}).")

    # plots=True also saves Ultralytics' pictures (its confusion matrix uses a much lower confidence)
    metrics = model.val(data=a.data, split=a.split, imgsz=a.imgsz, plots=True, verbose=False)
    print_table(results_table(metrics, model.names))
    tp, fp, fn, size_total, size_found, confusion, n = at_threshold(model, splits[a.split], names, a.conf, a.imgsz)
    print_threshold_tables(names, a.conf, tp, fp, fn, size_total, size_found)
    print_confusion(confusion, names, a.conf)
    print(f"\nModel: {a.model}   data: {a.data}   split: {a.split} ({n} images)   imgsz: {a.imgsz}")
    print(f"Pictures (confusion matrix, precision-recall curves): {metrics.save_dir}")


if __name__ == "__main__":
    main()
