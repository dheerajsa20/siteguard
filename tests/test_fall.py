"""Tests for fall.py: body_angle maths and FallTracker on synthetic sequences."""
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import fall    # noqa: E402

DT = 0.1                                       # 10 samples per second


def landmarks(shoulder_mid, hip_mid, half_width=20):
    """33 fake landmarks with only shoulders (11, 12) and hips (23, 24) set."""
    pts = [(0, 0)] * 33
    sx, sy = shoulder_mid
    hx, hy = hip_mid
    pts[11], pts[12] = (sx - half_width, sy), (sx + half_width, sy)
    pts[23], pts[24] = (hx - half_width, hy), (hx + half_width, hy)
    return pts


def first_fall(angles=None, aspects=None):
    """Feed a sequence to a new FallTracker; return the time of the first 'fallen', or None."""
    n = len(angles if angles is not None else aspects)
    angles = angles if angles is not None else [None] * n
    aspects = aspects if aspects is not None else [None] * n
    tr = fall.FallTracker()
    for i in range(n):
        if tr.update(7, i * DT, angles[i], aspects[i]):
            return round(i * DT, 2)
    return None


# ---------------------------------------------------------------- body_angle
def test_body_angle_standing_lying_and_leaning():
    assert fall.body_angle(landmarks((100, 100), (100, 200))) == pytest.approx(0)
    assert fall.body_angle(landmarks((100, 100), (200, 100))) == pytest.approx(90)
    assert fall.body_angle(landmarks((100, 100), (200, 200))) == pytest.approx(45)
    assert fall.body_angle(landmarks((100, 200), (100, 100))) == pytest.approx(0)   # upside down
    assert fall.body_angle(landmarks((100, 100), (100, 100))) is None


def test_body_angle_accepts_mediapipe_style_objects():
    class P:
        def __init__(self, x, y):
            self.x, self.y = x, y
    pts = [P(x, y) for x, y in landmarks((0, 0), (30, 30 * math.sqrt(3)))]
    assert fall.body_angle(pts) == pytest.approx(30)


# ---------------------------------------------------------------- FallTracker
def test_sudden_fall_triggers_after_hold_time():
    angles = [5] * 20 + [25, 45, 65, 85] + [85] * 20           # falls over 0.4 s at t=2.0
    t = first_fall(angles)
    assert t is not None
    down_since = 2.2                                            # first sample over 60 degrees
    assert t == pytest.approx(down_since + config.FALL_HOLD_SEC, abs=DT + 1e-9)


def test_lying_down_slowly_does_not_trigger():
    angles = [5 + 2 * k for k in range(41)] + [85] * 30          # 0 -> 85 degrees over 4 s
    assert first_fall(angles) is None


def test_walking_does_not_trigger():
    angles = [10 + 8 * math.sin(k) for k in range(100)]
    aspects = [0.4 + 0.05 * math.sin(k) for k in range(100)]
    assert first_fall(angles, aspects) is None


def test_quick_bend_that_comes_back_up_does_not_trigger():
    angles = [5] * 20 + [70] * 5 + [10] * 20                    # 0.5 s down, then up again
    assert first_fall(angles) is None


def test_aspect_ratio_backup_signal_triggers_without_pose():
    aspects = [0.4] * 20 + [0.9, 1.5, 2.2, 2.7] + [2.7] * 20
    assert first_fall(aspects=aspects) is not None


def test_slowly_widening_box_does_not_trigger():
    aspects = [0.4 + 0.02 * k for k in range(121)] + [2.8] * 20  # 0.4 -> 2.8 over 12 s
    assert first_fall(aspects=aspects) is None


def test_worker_already_lying_when_first_seen_does_not_trigger():
    assert first_fall([85] * 40, [2.5] * 40) is None


def test_old_samples_are_dropped_and_unseen_workers_forgotten():
    tr = fall.FallTracker()
    for i in range(100):
        tr.update(1, i * DT, 5, 0.4)
    assert len(tr.history[1]) <= config.FALL_WINDOW_SEC / DT + 1
    tr.update(2, 10.0 + config.FALL_FORGET_SEC + 1, 5, 0.4)    # worker 1 not seen for > 10 s
    assert 1 not in tr.history and 2 in tr.history


# ---------------------------------------------------------------- is_fallen (contract)
def test_is_fallen_with_crops_uses_aspect_ratio(monkeypatch):
    monkeypatch.setattr(fall, "pose_angle", lambda crop: None)  # as if no pose was found
    fall.reset()
    standing = np.zeros((200, 80, 3), np.uint8)
    lying = np.zeros((80, 200, 3), np.uint8)
    results = []
    for i in range(20):
        results.append(fall.is_fallen(3, standing, now=i * DT))
    for i in range(20, 40):
        results.append(fall.is_fallen(3, lying, now=i * DT))
    assert not any(results[:30])                                 # needs 1 s lying first
    assert results[-1] is True
    assert fall.is_fallen(4, np.zeros((0, 0, 3), np.uint8)) is False   # empty crop is safe


def test_wide_box_while_pose_says_upright_is_not_a_fall():
    # a worker bends over with arms out: the box turns wide, but the pose is still upright
    aspects = [0.4] * 20 + [0.9, 1.5, 2.2, 2.7] + [2.7] * 20
    angles = [5] * len(aspects)
    assert first_fall(angles, aspects) is None
