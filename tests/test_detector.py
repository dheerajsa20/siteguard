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

import detector        # noqa: E402
import evaluate        # noqa: E402
import extract_frames  # noqa: E402

CONTRACT_KEYS = {"persons", "helmets", "vests", "no_helmets", "no_vests", "ppe_model"}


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
    """Runs the real YOLO code path (stock config.PERSON_MODEL for people; no PPE if models/ppe.pt is missing)."""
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


def test_people_and_ppe_come_from_separate_models(monkeypatch, tmp_path):
    """People (and IDs) from the stock PERSON_MODEL, helmets/vests from ppe.pt."""
    import config
    import ultralytics
    loaded = []

    class FakeYOLO:
        def __init__(self, path):
            loaded.append(path)
            self.names = ({0: "person", 1: "bicycle"} if path == config.PERSON_MODEL
                          else {0: "Hardhat", 1: "NO-Hardhat", 2: "Person", 3: "Safety Vest"})

    ppe = tmp_path / "ppe.pt"
    ppe.write_bytes(b"x")
    monkeypatch.setattr(ultralytics, "YOLO", FakeYOLO)
    monkeypatch.setattr(config, "MODEL_PATH", str(ppe))
    monkeypatch.setattr(config, "PERSON_MODEL", "yolo11s.pt")
    for name, value in (("model", None), ("crop_model", None), ("_load_failed", False)):
        monkeypatch.setattr(detector, name, value)
    detector.load_model()
    assert loaded == ["yolo11s.pt", str(ppe)]
    assert detector.PPE_MODEL and detector.person_classes() == [0]      # COCO 'person' only
    assert detector.crop_model.names[0] == "Hardhat"

    # PERSON_MODEL = "" -> the old way: ppe.pt finds people too
    loaded.clear()
    monkeypatch.setattr(config, "PERSON_MODEL", "")
    monkeypatch.setattr(detector, "model", None)
    monkeypatch.setattr(detector, "crop_model", None)
    detector.load_model()
    assert loaded[0] == str(ppe) and detector.person_classes() == [2]
