"""Tests for the accuracy features: evidence states (wearing / not wearing / unknown),
temporal voting, and the second look at small workers (crop pass)."""
import os
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config    # noqa: E402
import detector  # noqa: E402
import rules     # noqa: E402

BIG = (7, 100, 100, 200, 400)                 # 300 px tall: clearly visible
SMALL = (8, 600, 300, 640, 390)               # 90 px tall: too small to judge by absence
HELMET = (130, 100, 170, 140, 0.9)            # on BIG's head
VEST = (100, 180, 200, 290, 0.9)              # on BIG's torso
FRAME = np.zeros((720, 1280, 3), np.uint8)


def det(persons, helmets=(), vests=(), no_h=(), no_v=()):
    return {"persons": list(persons), "helmets": list(helmets), "vests": list(vests),
            "no_helmets": list(no_h), "no_vests": list(no_v), "ppe_model": True}


def setup_function():
    rules.reset()


# ---------------------------------------------------------------- evidence states
def evidence(d, frame=FRAME):
    return {tid: info["evidence"] for tid, info in rules.current_violations(d, frame, []).items()}


def test_wearing_and_clearly_missing():
    assert evidence(det([BIG], [HELMET], [VEST]))[7] == {"no_helmet": 1, "no_vest": 1}
    assert evidence(det([BIG]))[7] == {"no_helmet": -1, "no_vest": -1}


def test_small_worker_needs_explicit_evidence():
    assert evidence(det([SMALL]))[8] == {"no_helmet": 0, "no_vest": 0}           # not seen != not worn
    no_helmet_box = (610, 302, 630, 318, 0.8)
    assert evidence(det([SMALL], no_h=[no_helmet_box]))[8]["no_helmet"] == -1    # explicitly seen


def test_head_cut_off_by_frame_edge_is_unknown():
    top = (9, 300, 0, 400, 300)
    assert evidence(det([top]))[9]["no_helmet"] == 0
    assert evidence(det([top]))[9]["no_vest"] == -1                                # torso is still visible


def test_worker_hidden_behind_another_is_unknown():
    behind = (10, 120, 100, 220, 380)             # further back (feet higher), mostly covered by BIG
    ev = evidence(det([BIG, behind]))
    assert ev[7] == {"no_helmet": -1, "no_vest": -1}          # the front worker is clearly visible
    assert ev[10] == {"no_helmet": 0, "no_vest": 0}           # the hidden one cannot be judged


# ---------------------------------------------------------------- voting
def run(frames, step=0.1):
    """frames: list of detections, one per step. Returns [(time, type)] of alerts."""
    fired, t = [], 1000.0
    for d in frames:
        fired += [(round(t - 1000, 1), v["type"]) for v in rules.check(d, FRAME, [], t)]
        t += step
    return fired


def test_flickering_helmet_detection_does_not_alarm():
    # the helmet is found only in 1 of every 3 frames (a small or blurry helmet): no alarm
    frames = [det([BIG], [HELMET] if i % 3 == 0 else [], [VEST]) for i in range(60)]
    assert run(frames) == []


def test_real_violation_alarms_even_with_some_wrong_frames():
    # no helmet, but the model wrongly sees one in 1 of every 10 frames: still one alarm
    frames = [det([BIG], [HELMET] if i % 10 == 0 else [], [VEST]) for i in range(60)]
    fired = run(frames)
    assert [t for _, t in fired] == ["no_helmet"] and fired[0][0] >= config.PERSIST_SEC


def test_unknown_frames_neither_help_nor_trigger():
    hidden = (10, 120, 100, 220, 380)
    fired = []
    t = 1000.0
    for _ in range(60):
        fired += [(v["track_id"], v["type"]) for v in rules.check(det([BIG, hidden]), FRAME, [], t)]
        t += 0.1
    assert sorted(fired) == [(7, "no_helmet"), (7, "no_vest")]   # only the visible worker
    assert not [f for f in fired if f[0] == 10]


# ---------------------------------------------------------------- second look (crop pass)
def test_crop_geometry_helpers():
    assert detector.crop_window((100, 100, 200, 400), (720, 1280), pad=0.1) == (90, 70, 210, 415)
    assert detector.crop_window((0, 0, 50, 100), (720, 1280), pad=0.5) == (0, 0, 75, 125)
    assert detector.to_frame((32, 64, 96, 128), 100, 200, 3.2) == (110, 220, 130, 240)
    merged = detector.merge_boxes([(10, 10, 50, 50, 0.6), (12, 11, 51, 49, 0.9), (200, 200, 240, 240, 0.7)])
    assert merged == [(12, 11, 51, 49, 0.9), (200, 200, 240, 240, 0.7)]


def test_crop_pass_finds_helmet_missed_in_full_frame(monkeypatch):
    """A fake second-stage model finds a helmet only if it gets the ENLARGED crop."""
    seen_sizes = []

    def fake_predict(crops, **kwargs):
        out = []
        for crop in crops:
            seen_sizes.append(crop.shape[:2])
            h, w = crop.shape[:2]
            boxes = SimpleNamespace(xyxy=np.array([[w * 0.3, h * 0.12, w * 0.7, h * 0.28]]),
                                    cls=np.array([0]), conf=np.array([0.8]))
            out.append(SimpleNamespace(boxes=_FakeBoxes(boxes)))
        return out

    monkeypatch.setattr(detector, "PPE_MODEL", True)
    monkeypatch.setattr(detector, "crop_model", SimpleNamespace(predict=fake_predict, names={0: "Hardhat"}))
    out = {"persons": [SMALL], "helmets": [], "vests": [], "no_helmets": [], "no_vests": [], "ppe_model": True}
    detector.refine_with_crops(FRAME, out)
    assert max(seen_sizes[0]) == config.CROP_SIZE            # the worker was enlarged
    assert len(out["helmets"]) == 1
    x1, y1, x2, y2, _ = out["helmets"][0]
    assert SMALL[1] - 10 <= x1 < x2 <= SMALL[3] + 10 and y1 < SMALL[2] + 30   # mapped back onto the head
    assert rules.has_helmet(SMALL[1:], out["helmets"])


def test_crop_pass_off_or_big_workers_untouched(monkeypatch):
    monkeypatch.setattr(detector, "PPE_MODEL", True)
    monkeypatch.setattr(config, "PPE_CROP_PASS", False)
    out = {"persons": [SMALL], "helmets": [], "vests": [], "no_helmets": [], "no_vests": [], "ppe_model": True}
    assert detector.refine_with_crops(FRAME, out)["helmets"] == []


class _FakeBoxes:
    """Looks like ultralytics Boxes: .xyxy/.cls/.conf with .cpu().numpy()."""
    def __init__(self, b):
        self.xyxy, self.cls, self.conf = (_Arr(b.xyxy), _Arr(b.cls), _Arr(b.conf))

    def __len__(self):
        return len(self.xyxy.a)


class _Arr:
    def __init__(self, a):
        self.a = a

    def cpu(self):
        return self

    def numpy(self):
        return self.a


# ---------------------------------------------------------------- vests
def test_vest_counts_for_crouching_worker():
    crouching = (300, 300, 500, 450)               # wide, short box: arms out / bent over
    vest = (360, 330, 430, 400, 0.9)               # a real vest, but small compared with the box
    assert rules.has_vest(crouching, [vest])


def test_neighbours_vest_does_not_count():
    worker = (100, 100, 200, 400)
    neighbours_vest = (190, 180, 290, 290, 0.9)    # mostly outside this worker's body
    assert not rules.has_vest(worker, [neighbours_vest])


def test_mid_size_worker_needs_explicit_no_vest():
    mid = (11, 400, 200, 460, 350)                 # 150 px tall: helmet judged, vest only if explicit
    ev = evidence(det([mid]))[11]
    assert ev == {"no_helmet": -1, "no_vest": 0}
    no_vest_box = (405, 240, 455, 300, 0.8)
    assert evidence(det([mid], no_v=[no_vest_box]))[11]["no_vest"] == -1


# ---------------------------------------------------------------- overlay shows confirmed state only
def test_overlay_shows_confirmed_violations_only():
    flicker = [det([BIG], [HELMET] if i % 3 == 0 else [], [VEST]) for i in range(40)]
    run(flicker)
    assert rules.confirmed_types(7) == set()          # raw frames said "no helmet" 2/3 of the time
    rules.reset()
    run([det([BIG], [], [VEST]) for _ in range(40)])
    assert rules.confirmed_types(7) == {"no_helmet"}


def test_tracker_follows_people_only(monkeypatch):
    """detect() must ask the tracker for person classes only (helmets/vests would be dropped)."""
    calls = {}

    class FakeModel:
        names = {0: "Hardhat", 1: "NO-Hardhat", 2: "Person", 3: "Safety Vest"}

        def track(self, frame, **kwargs):
            calls.update(kwargs)
            return [SimpleNamespace(boxes=None)]

    monkeypatch.setattr(detector, "model", FakeModel())
    monkeypatch.setattr(detector, "PPE_MODEL", True)
    detector.detect(FRAME)
    assert calls["classes"] == [2]


def test_no_fall_check_for_worker_cut_off_by_picture_edge(monkeypatch):
    calls = []
    monkeypatch.setattr(rules.fall_module, "is_fallen", lambda tid, crop, now=None: calls.append(tid) or True)
    cut = (12, 300, 600, 500, 720)                 # bottom of the box touches the bottom edge
    inside = (13, 600, 300, 700, 600)
    types = {tid: i["types"] for tid, i in rules.current_violations(det([cut, inside]), FRAME, [], 1.0).items()}
    assert calls == [13] and "fall" not in types[12] and "fall" in types[13]
