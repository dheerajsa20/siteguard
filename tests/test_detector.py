"""Tests for detector.py and the detection helper scripts."""
import os
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import config          # noqa: E402
import detector        # noqa: E402
import evaluate        # noqa: E402
import extract_frames  # noqa: E402

CONTRACT_KEYS = {"persons", "helmets", "vests", "no_helmets", "no_vests", "ppe_model",
                 "neg_classes", "labels", "person_conf", "helmets_any"}


def test_class_mapping_for_ppe_model():
    names = {0: "Hardhat", 1: "Mask", 2: "NO-Hardhat", 3: "NO-Safety Vest", 4: "Person",
             5: "Safety Cone", 6: "Safety Vest", 7: "machinery"}
    mapped, unmapped = detector.check_classes(names, ppe_model=True)
    assert mapped == {"Hardhat": "helmets", "NO-Hardhat": "no_helmets", "NO-Safety Vest": "no_vests",
                      "Person": "persons", "Safety Vest": "vests"}
    assert unmapped == ["Mask", "Safety Cone", "machinery"]


def test_stock_model_keeps_only_people():
    assert detector._key("person", ppe_model=False) == "persons"
    assert detector._key("helmet", ppe_model=False) is None      # COCO has no helmets anyway
    assert detector._key("car", ppe_model=False) is None


def test_detect_returns_contract_with_real_model():
    """Runs the real YOLO code path (stock yolov8n.pt if models/ppe.pt is missing)."""
    if detector.load_model() is None:
        pytest.skip("YOLO model could not be loaded (no ultralytics or no internet for the first download)")
    frame = np.full((720, 1280, 3), 90, np.uint8)
    d = detector.detect(frame)
    assert set(d) == CONTRACT_KEYS
    assert isinstance(d["ppe_model"], bool)
    for tid, x1, y1, x2, y2 in d["persons"]:
        assert all(isinstance(v, int) for v in (tid, x1, y1, x2, y2))


def _write_video(path, frames):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 90))
    for f in frames:
        w.write(f)
    w.release()


def test_extract_frames_skips_near_duplicates(tmp_path):
    videos = tmp_path / "videos"
    videos.mkdir()
    still = [np.full((90, 160, 3), 100, np.uint8)] * 30                  # nothing changes
    changing = [np.full((90, 160, 3), 20 * i % 255, np.uint8) for i in range(30)]
    _write_video(videos / "still.mp4", still)
    _write_video(videos / "changing.mp4", changing)
    out = tmp_path / "frames"
    total = extract_frames.main(["--videos", str(videos), "--out", str(out), "--every", "5"])
    files = sorted(os.listdir(out))
    assert total == len(files)
    assert len([f for f in files if f.startswith("still_")]) == 1          # 6 candidates, 5 duplicates
    assert len([f for f in files if f.startswith("changing_")]) == 6       # every 5th frame differs


def test_evaluate_table_from_metrics():
    box = SimpleNamespace(ap_class_index=[0, 2], p=[0.9, 0.7], r=[0.8, 0.6], ap50=[0.85, 0.65],
                          ap=[0.5, 0.4], mp=0.8, mr=0.7, map50=0.75, map=0.45)
    rows = evaluate.results_table(SimpleNamespace(box=box), {0: "helmet", 1: "vest", 2: "person"})
    assert rows[0] == ("helmet", 0.9, 0.8, 0.85, 0.5)
    assert rows[1][0] == "person"
    assert rows[-1] == ("all", 0.8, 0.7, 0.75, 0.45)


def read_tracker(name):
    cfg = {}
    for line in open(os.path.join(ROOT, name)):
        line = line.split("#")[0].strip()
        if ":" in line:
            k, v = (x.strip() for x in line.split(":", 1))
            cfg[k] = v if not v.replace(".", "").isdigit() else float(v)
    return cfg


def test_tracker_settings_keep_ids_steady():
    """The default tracker re-identifies lost workers; both SiteGuard tracker files are more
    patient than Ultralytics' default (30) and let weak boxes keep tracks alive."""
    import config
    assert os.path.exists(os.path.join(ROOT, config.TRACKER))
    default = read_tracker(config.TRACKER)
    assert default["tracker_type"] == "botsort" and default["with_reid"] == "True"
    for name in ("siteguard_botsort.yaml", "siteguard_tracker.yaml"):
        cfg = read_tracker(name)
        assert cfg["track_buffer"] > 30
        assert cfg["track_low_thresh"] >= config.TRACK_CONF
    assert config.TRACK_CONF < config.CONF


def test_construction_safety_dataset_names_are_understood():
    """Class names of the Roboflow-style construction-safety models (25 classes, e.g. the
    'ConstructionSafetyMonitor-YOLOV8' weights): PPE and NO-PPE classes map, the rest is ignored."""
    names = dict(enumerate(['Excavator', 'Gloves', 'Construction-Hat', 'Ladder', 'Mask', 'NO-Construction-Hat',
                            'NO-Mask', 'NO-Safety-Vest', 'Person', 'SUV', 'Safety-Cone', 'Safety-Vest', 'bus']))
    mapped, unmapped = detector.check_classes(names, ppe_model=True)
    assert mapped == {"Construction-Hat": "helmets", "NO-Construction-Hat": "no_helmets",
                      "NO-Safety-Vest": "no_vests", "Person": "persons", "Safety-Vest": "vests"}
    assert "Excavator" in unmapped and "NO-Mask" in unmapped


class _T:
    """Stands in for a torch tensor: .cpu().numpy()."""
    def __init__(self, a):
        self.a = np.array(a)

    def cpu(self):
        return self

    def numpy(self):
        return self.a


def test_detect_reports_class_names_and_confidences(monkeypatch):
    names = {0: "Person", 1: "Construction-Hat", 2: "NO-Safety-Vest", 3: "NO-Mask", 4: "Safety-Cone"}
    class Boxes(SimpleNamespace):
        def __len__(self):
            return len(self.cls.a)
    boxes = Boxes(xyxy=_T([[0, 0, 100, 300], [20, 0, 60, 40], [10, 80, 90, 200],
                                     [30, 40, 50, 60], [200, 200, 220, 240]]),
                            cls=_T([0, 1, 2, 3, 4]), conf=_T([0.99, 0.94, 0.55, 0.89, 0.7]), id=_T([7, 0, 0, 0, 0]))
    fake = SimpleNamespace(names=names, track=lambda *a, **k: [SimpleNamespace(boxes=boxes)])
    monkeypatch.setattr(detector, "model", fake)
    monkeypatch.setattr(detector, "PPE_MODEL", True)
    monkeypatch.setattr(config, "SHOW_ALL_CLASSES", True)
    d = detector.detect(np.zeros((300, 300, 3), np.uint8))
    assert d["persons"] == [(7, 0, 0, 100, 300)] and d["person_conf"] == {7: pytest.approx(0.99)}
    assert d["helmets"] == [(20, 0, 60, 40, pytest.approx(0.94))]
    assert d["no_vests"] == []                       # 0.55 is below NO_PPE_CONF (0.6): no false alarm
    labels = {(n, k) for n, _, *_, k in d["labels"]}
    assert labels == {("Construction-Hat", "good"), ("NO-Mask", "bad"), ("Safety-Cone", "good")}
