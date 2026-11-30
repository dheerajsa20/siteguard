"""Tests for draw_zones.py (the parts that do not need a window)."""
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config      # noqa: E402
import draw_zones  # noqa: E402


def test_image_file_as_source(tmp_path):
    img = np.full((480, 640, 3), 50, np.uint8)
    path = str(tmp_path / "site.png")
    cv2.imwrite(path, img)
    frame = draw_zones.first_frame(path)
    assert frame.shape == (480, 640, 3)


def test_save_load_and_check_zones(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ZONES_FILE", str(tmp_path / "zones.json"))
    good = [[10, 10], [100, 10], [100, 100]]
    draw_zones.save_zones("cam1", [good])
    draw_zones.save_zones("cam2", [[[1, 1], [2, 2], [3, 1]]])           # other cameras are kept
    assert json.load(open(config.ZONES_FILE)) == {"cam1": [good], "cam2": [[[1, 1], [2, 2], [3, 1]]]}
    assert draw_zones.load_zones("cam1") == [good]
    assert draw_zones.check_zones([good], 640, 480) == []
    problems = draw_zones.check_zones([[[10, 10], [900, 10], [100, 100]]], 640, 480)
    assert len(problems) == 1 and "outside" in problems[0]


def test_list_mode_needs_no_window(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ZONES_FILE", str(tmp_path / "zones.json"))
    path = str(tmp_path / "site.jpg")
    cv2.imwrite(path, np.zeros((360, 640, 3), np.uint8))
    draw_zones.save_zones("cam1", [[[0, 0], [50, 0], [50, 50]]])
    assert draw_zones.main(["--source", path, "--list"]) == []
