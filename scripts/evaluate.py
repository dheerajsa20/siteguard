"""Evaluate a trained YOLO model on a labelled dataset and print a table.

Usage:
  python scripts/evaluate.py --data datasets/ppe/data.yaml
  python scripts/evaluate.py --model models/ppe.pt --data datasets/ppe/data.yaml --split test

--data is the data.yaml file that comes with the Roboflow download
(YOLOv8 format). The numbers printed are measured by Ultralytics' model.val().
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402


def results_table(metrics, names):
    """Turn the result of model.val() into a list of rows:
    (class, precision, recall, mAP50, mAP50-95). The last row is 'all'."""
    box = metrics.box
    rows = []
    for i, c in enumerate(box.ap_class_index):
        rows.append((names[int(c)], float(box.p[i]), float(box.r[i]), float(box.ap50[i]), float(box.ap[i])))
    rows.append(("all", float(box.mp), float(box.mr), float(box.map50), float(box.map)))
    return rows


def print_table(rows):
    print(f"\n{'class':<20} {'precision':>9} {'recall':>7} {'mAP50':>7} {'mAP50-95':>9}")
    print("-" * 56)
    for name, p, r, m50, m in rows:
        if name == "all":
            print("-" * 56)
        print(f"{name:<20} {p:>9.3f} {r:>7.3f} {m50:>7.3f} {m:>9.3f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=config.MODEL_PATH)
    ap.add_argument("--data", required=True, help="path to the dataset's data.yaml")
    ap.add_argument("--split", default="val", choices=["val", "test"])
    ap.add_argument("--imgsz", type=int, default=640)
    a = ap.parse_args()

    if not os.path.exists(a.model):
        raise SystemExit(f"Model {a.model} not found. Train it with notebooks/train_ppe.ipynb first.")
    from ultralytics import YOLO
    model = YOLO(a.model)
    metrics = model.val(data=a.data, split=a.split, imgsz=a.imgsz, plots=False, verbose=False)
    print_table(results_table(metrics, model.names))
    print(f"\nModel: {a.model}   data: {a.data}   split: {a.split}   imgsz: {a.imgsz}")


if __name__ == "__main__":
    main()
