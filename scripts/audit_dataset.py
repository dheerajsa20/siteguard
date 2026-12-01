"""Check a YOLO-format dataset (e.g. the Roboflow download) BEFORE training on it.

It answers: is the data good enough, or will the model learn the wrong thing?
  1. Class balance      instances and images per class in each split (train / valid / test)
  2. Label errors       broken lines, unknown class numbers, boxes outside the image, empty boxes,
                        the same box labelled twice
  3. Object sizes       how many boxes are tiny at the 640 px training size (hard to learn)
  4. Duplicates         the same (or almost the same) image twice, and test/valid images that are
                        copies of training images: those make the test scores look better than reality
  5. PPE labels         people whose head has NO helmet label at all (neither "helmet" nor
                        "no helmet"): often a forgotten annotation. Same for vests.
                        Also helmet + no-helmet labels on the same head (contradiction).

It only reads files; it changes nothing. Works on its own (needs only numpy, opencv and pyyaml or
ultralytics), so it can be copied into a Kaggle / Colab notebook.

Usage:
  python scripts/audit_dataset.py --data path/to/data.yaml
  python scripts/audit_dataset.py --data path/to/data.yaml --out audit_out    # + problems.csv and pictures
"""
import argparse
import csv
import glob
import os
from collections import Counter, defaultdict

import cv2
import numpy as np

IMAGE_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
TRAIN_SIZE = 640          # boxes are measured at the size the model is trained at
NEAR_DUPLICATE_BITS = 4   # two images whose 64-bit picture fingerprints differ in <= 4 bits look the same

# class names (lower case) that mean each PPE role; others are reported but not checked
ROLES = {
    "person": {"person", "worker"},
    "helmet": {"hardhat", "helmet", "hard hat", "hard-hat"},
    "no_helmet": {"no-hardhat", "no_hardhat", "no hardhat", "no-helmet", "no_helmet", "no helmet", "head"},
    "vest": {"safety vest", "safety-vest", "safety_vest", "vest"},
    "no_vest": {"no-safety vest", "no_safety_vest", "no-safety-vest", "no-vest", "no_vest", "no vest"},
}


# ------------------------------------------------------------------ reading the dataset
def find_split_dir(base, entry):
    """data.yaml paths are relative in different ways (Roboflow writes '../train/images').
    Try the usual places and return the folder that exists, or None."""
    entry = entry.replace("\\", "/")
    for cand in (os.path.join(base, entry), os.path.join(base, entry.lstrip("./")),
                 os.path.join(base, entry.replace("../", "", 1)), entry):
        cand = os.path.normpath(cand)
        if os.path.isdir(cand):
            return cand
    return None


def read_data_yaml(path):
    """-> (names {id: name}, {split: images folder})"""
    try:
        import yaml
        with open(path) as f:
            data = yaml.safe_load(f)
    except ImportError:                           # no pyyaml: Ultralytics has its own reader
        from ultralytics.utils import YAML
        data = YAML.load(path)
    names = data["names"]
    names = dict(enumerate(names)) if isinstance(names, list) else {int(k): v for k, v in names.items()}
    base = os.path.dirname(os.path.abspath(path))
    if data.get("path"):
        base = data["path"] if os.path.isabs(data["path"]) else os.path.join(base, data["path"])
    splits = {}
    for split in ("train", "val", "test"):
        if data.get(split):
            folder = find_split_dir(base, str(data[split]))
            if folder:
                splits[split] = folder
            else:
                print(f"WARNING: {split} folder '{data[split]}' not found")
    return names, splits


def label_path(image_path):
    """images/abc.jpg -> labels/abc.txt (the YOLO convention)."""
    folder, name = os.path.split(image_path)
    parent, last = os.path.split(folder)
    labels = os.path.join(parent, "labels") if last == "images" else folder.replace(
        os.sep + "images" + os.sep, os.sep + "labels" + os.sep)
    return os.path.join(labels, os.path.splitext(name)[0] + ".txt")


def read_labels(path, n_classes):
    """-> (boxes [(cls, xc, yc, w, h)], problems [text])"""
    boxes, problems = [], []
    if not os.path.exists(path):
        return boxes, ["no label file (treated as an image with nothing in it)"]
    for i, line in enumerate(open(path), 1):
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 5:
            problems.append(f"line {i}: {len(parts)} numbers instead of 5 (polygon or broken line)")
            continue
        try:
            c, xc, yc, w, h = int(float(parts[0])), *map(float, parts[1:])
        except ValueError:
            problems.append(f"line {i}: not numbers")
            continue
        if not 0 <= c < n_classes:
            problems.append(f"line {i}: class {c} does not exist")
            continue
        if w <= 0 or h <= 0:
            problems.append(f"line {i}: empty box (width or height 0)")
            continue
        if xc - w / 2 < -0.01 or yc - h / 2 < -0.01 or xc + w / 2 > 1.01 or yc + h / 2 > 1.01:
            problems.append(f"line {i}: box goes outside the image")
        boxes.append((c, xc, yc, w, h))
    return boxes, problems


# ------------------------------------------------------------------ geometry
def to_xyxy(b):
    _, xc, yc, w, h = b
    return (xc - w / 2, yc - h / 2, xc + w / 2, yc + h / 2)


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def centre_inside(box, region):
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] <= cx <= region[2] and region[1] <= cy <= region[3]


def head_region(p):
    """Same idea as rules.head_region: top quarter of the person, a little wider and higher."""
    x1, y1, x2, y2 = p
    w, h = x2 - x1, y2 - y1
    return (x1 - 0.1 * w, y1 - 0.1 * h, x2 + 0.1 * w, y1 + 0.25 * h)


def body_region(p):
    x1, y1, x2, y2 = p
    h = y2 - y1
    return (x1, y1 + 0.1 * h, x2, y1 + 0.9 * h)


def size_bucket(longest_px):
    if longest_px < 16:
        return "tiny <16px"
    if longest_px < 32:
        return "small 16-32px"
    if longest_px < 96:
        return "medium 32-96px"
    return "large >=96px"


# ------------------------------------------------------------------ duplicates
def fingerprint(gray):
    """64-bit 'difference hash': is each pixel brighter than its right neighbour, on a 9x8
    shrunken picture. Copies, re-encoded or slightly resized images give (almost) the same bits."""
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    return np.packbits((small[:, 1:] > small[:, :-1]).flatten())        # 8 bytes


def hamming(one, many):
    """Number of different bits between one fingerprint and each row of many."""
    return np.unpackbits(np.bitwise_xor(many, one), axis=1).sum(axis=1)


def find_duplicates(items, max_bits=NEAR_DUPLICATE_BITS):
    """items: [(split, file, fingerprint)]. Returns [(split_a, file_a, split_b, file_b, bits)]."""
    if not items:
        return []
    fps = np.stack([f for _, _, f in items])
    pairs = []
    for i in range(len(items) - 1):
        bits = hamming(fps[i], fps[i + 1:])
        for j in np.nonzero(bits <= max_bits)[0]:
            a, b = items[i], items[i + 1 + j]
            pairs.append((a[0], a[1], b[0], b[1], int(bits[j])))
    return pairs


# ------------------------------------------------------------------ the audit
def roles_of(names):
    """{role: set of class ids} from the class names."""
    out = defaultdict(set)
    for i, n in names.items():
        for role, words in ROLES.items():
            if n.lower().strip() in words:
                out[role].add(i)
    return out


def audit(data_yaml, out_dir=None, max_pictures=40):
    names, splits = read_data_yaml(data_yaml)
    roles = roles_of(names)
    report = {"names": names, "splits": {}, "problems": [], "duplicates": [], "ppe": Counter(),
              "has_helmet_classes": bool(roles.get("helmet") or roles.get("no_helmet"))}
    fingerprints = []

    for split, folder in splits.items():
        images = sorted(p for p in glob.glob(os.path.join(folder, "*")) if p.lower().endswith(IMAGE_EXT))
        inst, imgs_with, sizes = Counter(), Counter(), defaultdict(Counter)
        background = 0
        for img_path in images:
            rel = os.path.relpath(img_path, os.path.dirname(folder))
            boxes, problems = read_labels(label_path(img_path), len(names))
            for p in problems:
                report["problems"].append((split, rel, p))
            gray = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
            if gray is None:
                report["problems"].append((split, rel, "image cannot be opened"))
                continue
            fingerprints.append((split, rel, fingerprint(gray)))
            H, W = gray.shape
            scale = TRAIN_SIZE / max(H, W)
            if not boxes:
                background += 1
            for c in {b[0] for b in boxes}:
                imgs_with[c] += 1
            xyxy = [to_xyxy(b) for b in boxes]
            for b, bx in zip(boxes, xyxy):
                inst[b[0]] += 1
                sizes[b[0]][size_bucket(max(b[3] * W, b[4] * H) * scale)] += 1
            # the same object labelled twice
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    if boxes[i][0] == boxes[j][0] and iou(xyxy[i], xyxy[j]) > 0.9:
                        report["problems"].append((split, rel, f"{names[boxes[i][0]]} labelled twice"))
            check_ppe_labels(split, rel, boxes, xyxy, roles, names, H * scale, report)
        report["splits"][split] = {"images": len(images), "background": background, "instances": inst,
                                   "images_with": imgs_with, "sizes": sizes}

    report["duplicates"] = find_duplicates(fingerprints)
    print_report(report)
    if out_dir:
        save_outputs(report, splits, out_dir, max_pictures)
    return report


def check_ppe_labels(split, rel, boxes, xyxy, roles, names, img_h_px, report):
    """People whose head / body has no helmet / vest label at all, and contradicting labels."""
    def of(role):
        return [bx for b, bx in zip(boxes, xyxy) if b[0] in roles.get(role, ())]
    people = [p for p in of("person") if (p[3] - p[1]) * img_h_px >= 60]     # big enough to label PPE
    helmets, no_helmets, vests, no_vests = of("helmet"), of("no_helmet"), of("vest"), of("no_vest")
    for p in people:
        report["ppe"]["people checked"] += 1
        if roles.get("helmet") or roles.get("no_helmet"):
            if not any(centre_inside(h, head_region(p)) for h in helmets + no_helmets):
                report["ppe"]["person with no helmet / no-helmet label on the head"] += 1
                report["problems"].append((split, rel, "person without any helmet label (forgotten?)"))
        if roles.get("vest") or roles.get("no_vest"):
            if not any(centre_inside(v, body_region(p)) for v in vests + no_vests):
                report["ppe"]["person with no vest / no-vest label on the body"] += 1
                report["problems"].append((split, rel, "person without any vest label (forgotten?)"))
    for yes, no, what in ((helmets, no_helmets, "helmet"), (vests, no_vests, "vest")):
        for a in yes:
            if any(iou(a, b) > 0.5 for b in no):
                report["ppe"][f"{what} AND no-{what} on the same spot"] += 1
                report["problems"].append((split, rel, f"{what} and no-{what} labelled on the same object"))


# ------------------------------------------------------------------ output
def print_report(r):
    names = r["names"]
    print("\n=== 1. CLASS BALANCE (instances / images containing the class) ===")
    splits = list(r["splits"])
    print(f"{'class':<22}" + "".join(f"{s:>18}" for s in splits))
    for c, n in names.items():
        if any(r["splits"][s]["instances"][c] for s in splits):          # skip classes with no labels at all
            print(f"{n:<22}" + "".join(f"{r['splits'][s]['instances'][c]:>9} /{r['splits'][s]['images_with'][c]:>6} "
                                       for s in splits))
    for s in splits:
        d = r["splits"][s]
        print(f"{s}: {d['images']} images, {d['background']} with no labels")
    train = r["splits"].get("train")
    if train:
        used = {c: n for c, n in train["instances"].items() if n}
        if used:
            lo, hi = min(used, key=used.get), max(used, key=used.get)
            print(f"Imbalance (train): {names[hi]} {used[hi]} vs {names[lo]} {used[lo]} "
                  f"= {used[hi] / used[lo]:.1f}x")
        missing = [names[c] for c in names if not train["instances"][c]]
        if missing:
            print(f"Classes with NO training examples ({len(missing)}): {missing[:15]}"
                  + (" ..." if len(missing) > 15 else ""))

    print("\n=== 2. LABEL ERRORS ===")
    kinds = Counter(p.split(": ", 1)[-1] if p.startswith("line") else p for _, _, p in r["problems"]
                    if "forgotten" not in p and "same object" not in p)
    for k, n in kinds.most_common():
        print(f"{n:>6}  {k}")
    if not kinds:
        print("  none found")

    print(f"\n=== 3. OBJECT SIZES at {TRAIN_SIZE} px (train) ===")
    if train:
        buckets = ["tiny <16px", "small 16-32px", "medium 32-96px", "large >=96px"]
        print(f"{'class':<22}" + "".join(f"{b:>16}" for b in buckets))
        for c, n in names.items():
            total = sum(train["sizes"][c].values())
            if total:
                print(f"{n:<22}" + "".join(f"{100 * train['sizes'][c][b] / total:>15.0f}%" for b in buckets))

    print("\n=== 4. DUPLICATE IMAGES ===")
    dups = r["duplicates"]
    by_kind = Counter("same split" if a == b else f"{a} <-> {b}" for a, _, b, _, _ in dups)
    for k, n in by_kind.most_common():
        print(f"{n:>6}  pairs: {k}")
    leaks = [d for d in dups if d[0] != d[2]]
    if leaks:
        print(f"  LEAK: {len(leaks)} valid/test images are (near) copies of other-split images:"
              " the test score is too optimistic.")
    if not dups:
        print("  none found")

    print("\n=== 5. PPE LABELS ===")
    for k, n in r["ppe"].items():
        print(f"{n:>6}  {k}")
    checked = r["ppe"]["people checked"]
    if checked and not r["has_helmet_classes"]:
        print("  no helmet / no-helmet classes in this dataset, nothing to check")
    elif checked:
        miss = r["ppe"]["person with no helmet / no-helmet label on the head"]
        print(f"  {100 * miss / checked:.0f}% of people have no helmet label of either kind. If many of them "
              "clearly show a head, the labels are incomplete and the model learns 'no label = nothing there'.")
    else:
        print("  no person class found (or no person taller than 60 px), nothing checked")


def save_outputs(r, splits, out_dir, max_pictures):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "problems.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["split", "file", "problem"])
        w.writerows(r["problems"])
    with open(os.path.join(out_dir, "duplicates.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["split_a", "file_a", "split_b", "file_b", "different_bits"])
        w.writerows(r["duplicates"])
    # pictures of the first problem images, boxes drawn, to look at by eye
    drawn = 0
    for split, rel, _ in r["problems"]:
        if drawn >= max_pictures:
            break
        img_path = os.path.join(os.path.dirname(splits[split]), rel)
        img = cv2.imread(img_path)
        if img is None:
            continue
        H, W = img.shape[:2]
        boxes, _ = read_labels(label_path(img_path), len(r["names"]))
        for b in boxes:
            x1, y1, x2, y2 = to_xyxy(b)
            p1, p2 = (int(x1 * W), int(y1 * H)), (int(x2 * W), int(y2 * H))
            cv2.rectangle(img, p1, p2, (0, 0, 255), 2)
            cv2.putText(img, r["names"][b[0]], (p1[0], max(12, p1[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX,
                        0.5, (0, 0, 255), 1)
        cv2.imwrite(os.path.join(out_dir, f"{drawn:03d}_{split}_{os.path.basename(rel)}"), img)
        drawn += 1
    print(f"\nSaved problems.csv, duplicates.csv and {drawn} pictures with boxes to {out_dir}/")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, help="the dataset's data.yaml")
    ap.add_argument("--out", help="folder for problems.csv, duplicates.csv and pictures of problem images")
    ap.add_argument("--max-pictures", type=int, default=40)
    a = ap.parse_args()
    audit(a.data, a.out, a.max_pictures)
