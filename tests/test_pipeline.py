"""End-to-end test: main.main() on the synthetic video, with a fake detector.

The real main loop, rules, alerts and database run; only detector.detect is
replaced by tests/fake_detector.py (which finds coloured boxes in the frames).
Everything is written to a temporary folder, never to the project folders.
"""
import json
import os
import sqlite3
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config            # noqa: E402
import db                # noqa: E402
import detector          # noqa: E402
import main              # noqa: E402
import rules             # noqa: E402
import alerts            # noqa: E402
import fake_detector     # noqa: E402
import make_test_video   # noqa: E402

UNSAFE_ID, SAFE_ID = 1, 2
EXPECTED_TYPES = {"no_helmet", "no_vest", "zone", "fall"}   # worker 1 falls at 7 s


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    """Make the synthetic video once for all tests in this file."""
    return make_test_video.make(str(tmp_path_factory.mktemp("video") / "synthetic.mp4"))


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Point the database, snapshots, live frame and zones at a temporary folder."""
    zones_file = tmp_path / "zones.json"
    zones_file.write_text(json.dumps({"cam1": [make_test_video.ZONE]}))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "SNAP_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setattr(config, "LIVE_FRAME", str(tmp_path / "snapshots" / "latest.jpg"))
    monkeypatch.setattr(config, "ZONES_FILE", str(zones_file))
    monkeypatch.setattr(detector, "detect", fake_detector.detect)
    monkeypatch.setattr(config, "SOUND_ENABLED", False)   # no sirens from the speaker during tests
    alerts.reset()
    alerts._telegram = False                              # never send real Telegram messages from tests
    db.close()
    rules.reset()
    yield tmp_path
    alerts.flush(5)
    alerts.reset()
    db.close()


def _wait_for_rows(path, n, timeout=15.0):
    """Alerts are written by background threads: wait until n rows exist."""
    end = time.time() + timeout
    rows = []
    while time.time() < end:
        if os.path.exists(path):
            with sqlite3.connect(path) as c:
                rows = c.execute("SELECT ts, camera, track_id, type, snapshot FROM violations").fetchall()
            if len(rows) >= n:
                break
        time.sleep(0.1)
    time.sleep(0.5)                       # give any unexpected extra alert time to arrive
    with sqlite3.connect(path) as c:
        return c.execute("SELECT ts, camera, track_id, type, snapshot FROM violations").fetchall()


def test_fake_detector_sees_both_workers(video):
    import cv2
    cap = cv2.VideoCapture(video)
    cap.set(cv2.CAP_PROP_POS_FRAMES, 50)          # t = 2 s
    ok, frame = cap.read()
    cap.release()
    assert ok
    d = fake_detector.detect(frame)
    ids = sorted(p[0] for p in d["persons"])
    assert ids == [UNSAFE_ID, SAFE_ID]
    assert len(d["helmets"]) == 1 and len(d["vests"]) == 1


def test_pipeline_end_to_end(video, sandbox, monkeypatch):
    fired = []
    real_alert = alerts.alert

    def spy(violation, frame, camera="cam1"):
        fired.append((violation["track_id"], violation["type"]))
        return real_alert(violation, frame, camera)

    monkeypatch.setattr(alerts, "alert", spy)

    main.main(["--source", video, "--no-display", "--camera", "cam1"])

    # 1. alerts raised by the main loop: exactly one per type for the unsafe worker
    unsafe = sorted(t for tid, t in fired if tid == UNSAFE_ID)
    assert unsafe == sorted(EXPECTED_TYPES), fired
    assert [t for tid, t in fired if tid == SAFE_ID] == [], fired

    # 2. database rows, one per alert
    rows = _wait_for_rows(config.DB_PATH, len(fired))
    assert sorted((r[2], r[3]) for r in rows) == sorted(fired)
    for ts, camera, _tid, _type, snap in rows:
        assert camera == "cam1"
        time.strptime(ts, "%Y-%m-%d %H:%M:%S")          # contract timestamp format
        # 3. snapshot files on disk, inside the temporary folder
        assert snap and os.path.exists(snap), snap
        assert os.path.abspath(snap).startswith(str(sandbox))

    # 4. the live frame for the dashboard was written
    assert os.path.exists(config.LIVE_FRAME)


def test_loop_keeps_the_clock_running_and_save_writes_video(video, sandbox, monkeypatch):
    """--loop replays the 10 s video; the rules clock must keep counting up (not restart at 0),
    so with a 5 s cooldown the unsafe worker is reported again in every loop."""
    import cv2
    monkeypatch.setattr(config, "COOLDOWN_SEC", 5.0)
    out = str(sandbox / "out.mp4")
    counts = main.main(["--source", video, "--no-display", "--loop", "--max-frames", "600", "--save", out])
    # 600 frames = 24 s of video: no-helmet alerts near 3, 8, 13, 18 and 23 s.
    # If the clock restarted at 0 on each loop, the cooldown would block loops 2 and 3 (only 2 alerts).
    assert counts["no_helmet"] >= 4, counts
    cap = cv2.VideoCapture(out)
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 600
    assert (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))) == (1280, 720)
    cap.release()


def test_legend_is_drawn_in_the_corner():
    import numpy as np
    frame = np.full((720, 1280, 3), 200, np.uint8)
    out = main.draw_legend(frame.copy())
    assert out.shape == frame.shape
    assert out[700, 15].mean() < 150          # bottom-left darkened by the legend box
    assert out[20, 1260].mean() == 200        # the rest of the frame is untouched


def test_main_reloads_zones_saved_while_running(video, sandbox, monkeypatch):
    """The web console saves zones.json while main.py runs: main.py must pick them up."""
    with open(config.ZONES_FILE, "w") as f:
        json.dump({"cam1": []}, f)                          # no zones at the start
    calls = []

    def detect_and_save_zone_once(frame):
        calls.append(1)
        if len(calls) == 10:                                # a supervisor draws the zone now
            with open(config.ZONES_FILE, "w") as f:
                json.dump({"cam1": [make_test_video.ZONE]}, f)
            later = time.time() + 5                         # make sure the file time really changes
            os.utime(config.ZONES_FILE, (later, later))
        return fake_detector.detect(frame)

    monkeypatch.setattr(detector, "detect", detect_and_save_zone_once)
    counts = main.main(["--source", video, "--no-display", "--loop", "--max-frames", "500"])
    assert counts["zone"] >= 1, counts


def test_only_one_detector_runs_and_it_says_what_it_plays(video, sandbox, monkeypatch):
    """A second main.py must not start: two detectors wrote the same live frame and the
    console jumped between an old and a new video."""
    state = os.path.dirname(config.LIVE_FRAME)
    lock = main.single_instance()
    try:
        with pytest.raises(SystemExit, match="already running"):
            main.main(["--source", video, "--no-display", "--max-frames", "5"])
    finally:
        lock.close()
    seen = {}
    real_detect = detector.detect

    def detect_and_peek(frame):
        with open(os.path.join(state, "detector.json")) as f:
            seen.update(json.load(f))
        return real_detect(frame)
    monkeypatch.setattr(detector, "detect", detect_and_peek)
    main.main(["--source", video, "--no-display", "--max-frames", "30"])
    assert seen["source"] == "synthetic.mp4" and seen["camera"] == "cam1"
    assert not os.path.exists(os.path.join(state, "detector.json"))      # removed on exit
    assert main.source_label("rtsp://user:secret@10.0.0.5/stream") == "IP camera 10.0.0.5"
    assert main.source_label("rtsp://admin:p@ss@10.0.0.6:554/cam/realmonitor?channel=1&subtype=0") == "IP camera 10.0.0.6"
    assert main.source_label("0") == "webcam 0"


def test_realtime_plays_at_video_speed(video, sandbox):
    t0 = time.time()
    main.main(["--source", video, "--no-display", "--realtime", "--max-frames", "50"])   # 2 s at 25 fps
    assert 1.5 <= time.time() - t0 < 6


def test_label_style_names_classes_and_shows_attention():
    import cv2
    import numpy as np
    frame = np.full((720, 1280, 3), 90, np.uint8)
    det = {"persons": [(1, 100, 100, 400, 700)], "person_conf": {1: 0.99},
           "labels": [("NO-Safety-Vest", 0.97, 150, 300, 350, 500, "bad")]}
    out = main.draw_labels(frame.copy(), det, {1: {"no_vest"}})
    red = (out[:, :, 2] > 200) & (out[:, :, 0] < 60) & (out[:, :, 1] < 60)
    assert red[600:720, 900:1280].sum() > 500          # "Attention!" in the bottom-right corner
    calm = main.draw_labels(frame.copy(), {"persons": [(1, 100, 100, 400, 700)]}, {})
    red = (calm[:, :, 2] > 200) & (calm[:, :, 0] < 60) & (calm[:, :, 1] < 60)
    assert red.sum() == 0                              # nothing wrong: no red at all
    assert cv2.mean(calm)[0] != cv2.mean(frame)[0]     # but the worker box was drawn


def test_live_camera_reconnects_after_the_stream_drops(monkeypatch):
    """A CCTV stream that stops (Wi-Fi blip, camera reboot) is opened again instead of
    stopping the detector."""
    opened = []

    class Cap:
        def __init__(self, n):
            self.n = n

        def read(self):
            return False, None                       # the stream has stopped

        def release(self):
            pass

    def fake_open(src):
        opened.append(src)
        if len(opened) < 2:
            raise SystemExit("camera still offline")
        return Cap(len(opened)), True
    monkeypatch.setattr(main, "open_source", fake_open)
    monkeypatch.setattr(main.time, "sleep", lambda s: None)
    old = main.LatestFrameReader(Cap(0))
    reader, cap = main.reopen_live("rtsp://u:p@10.0.0.5/s", old, Cap(0))
    assert old.stopped and len(opened) == 2 and cap.n == 2
    reader.stop()


def test_source_can_come_from_the_environment(video, sandbox, monkeypatch):
    seen = {}
    monkeypatch.setenv("SITEGUARD_SOURCE", video)
    real = main.open_source
    monkeypatch.setattr(main, "open_source", lambda src: (seen.setdefault("src", src), real(src))[1])
    main.main(["--no-display", "--max-frames", "5"])
    assert seen["src"] == video


def test_open_source_explains_missing_and_unreadable_files(tmp_path):
    (tmp_path / "video-4.mp4").write_bytes(b"\x00" * 100)          # exists, but not a real video
    with pytest.raises(SystemExit) as e:
        main.open_source(str(tmp_path / "video4.mp4"))             # typo: missing dash
    assert "not found" in str(e.value) and "video-4.mp4" in str(e.value)
    with pytest.raises(SystemExit) as e:
        main.open_source(str(tmp_path / "video-4.mp4"))
    assert "could not be read" in str(e.value) and "convert_video.py" in str(e.value)
