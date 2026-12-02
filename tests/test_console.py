"""Tests for the web console backend (console/server.py, console/data.py) with FastAPI's TestClient.
Everything uses a temporary database, snapshot folder, zones and settings files."""
import json
import os
import sqlite3
import sys
import threading
import time
from datetime import date, datetime, timedelta

import cv2
import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")                     # FastAPI's TestClient needs it

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import config                    # noqa: E402
import db                        # noqa: E402
from console import data         # noqa: E402
from console.server import app   # noqa: E402

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)


def ts(day, hms):
    return f"{day.isoformat()} {hms}"


def write_jpeg(path, w=1280, h=720, value=90):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cv2.imwrite(path, np.full((h, w, 3), value, np.uint8))


@pytest.fixture
def env(tmp_path, monkeypatch):
    snaps = tmp_path / "snapshots"
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "site.db"))
    monkeypatch.setattr(config, "SNAP_DIR", str(snaps))
    monkeypatch.setattr(config, "LIVE_FRAME", str(snaps / "latest.jpg"))
    monkeypatch.setattr(config, "ZONES_FILE", str(tmp_path / "zones.json"))
    monkeypatch.setattr(config, "ZONES_META_FILE", str(tmp_path / "zones_meta.json"))
    monkeypatch.setattr(config, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(config, "ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.setattr(config, "AUDIO_DIR", str(tmp_path / "audio"))
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    db.close()
    db.init_db()
    rows = [  # (ts, camera, track, type, snapshot name or None)
        (ts(TODAY, "08:15:00"), "cam1", 3, "no_helmet", "a_3_no_helmet.jpg"),
        (ts(TODAY, "08:40:00"), "cam1", 3, "no_vest", "b_3_no_vest.jpg"),
        (ts(TODAY, "09:05:00"), "cam2", 5, "zone", "c_5_zone.jpg"),
        (ts(TODAY, "09:30:00"), "cam1", 7, "fall", None),                 # snapshot missing on disk
        (ts(TODAY, "09:45:00"), "cam1", 8, "zone", "fake_d_8_zone.jpg"),  # sample data from fake_data.py
        (ts(YESTERDAY, "14:00:00"), "cam1", 2, "no_helmet", "e_2_no_helmet.jpg"),
    ]
    for t, cam, tid, vtype, snap in rows:
        path = os.path.join(str(snaps), snap or "missing.jpg").replace("\\", "/")
        if snap:
            write_jpeg(path)
        db.log_violation(t, cam, tid, vtype, path)
    db.close()
    with TestClient(app) as client:
        yield client
    db.close()


# ------------------------------------------------------------------ summary, timeline, health
def test_summary_counts_score_and_change(env):
    s = env.get("/api/summary").json()
    assert s["counts"] == {"no_helmet": 1, "no_vest": 1, "zone": 2, "fall": 1}
    assert s["counts_prev"] == {"no_helmet": 1, "no_vest": 0, "zone": 0, "fall": 0}
    assert s["score"] == 100 - (3 + 2 + 5 * 2 + 10) == 75 and s["score_band"] == "warn"
    assert s["score_prev"] == 97 and s["score_delta"] == -22
    assert s["total"] == 5 and s["total_prev"] == 1 and s["open_incidents"] == 5
    assert len(s["hourly_total"]) == 24 and s["hourly_total"][9] == 3
    assert s["hourly_score"][-1] == 75
    assert s["top_risks"]["most_frequent"]["type"] == "zone"
    assert s["top_risks"]["busiest_hour"] == {"hour": 9, "count": 3}
    assert s["top_risks"]["repeat_worker"]["track_id"] == 3
    assert s["fake_data"] is True


def test_summary_camera_filter_and_bad_input(env):
    s = env.get("/api/summary", params={"camera": "cam2"}).json()
    assert s["total"] == 1 and s["counts"]["zone"] == 1 and s["fake_data"] is False
    assert env.get("/api/summary", params={"date": "30/11/2026"}).status_code == 400
    assert env.get("/api/summary", params={"camera": "../x"}).status_code == 400
    assert env.get("/api/summary", params={"date": "2000-01-01"}).json()["total"] == 0


def test_timeline(env):
    t = env.get("/api/timeline", params={"date": TODAY.isoformat()}).json()
    assert t["hours"] == list(range(24))
    assert t["series"]["zone"][9] == 2 and t["series"]["no_helmet"][8] == 1
    assert sum(sum(v) for v in t["series"].values()) == 5


def test_health_follows_the_live_frame(env):
    h = env.get("/api/health").json()
    assert h["detector_running"] is False and h["live_frame_age"] is None
    assert h["database_ok"] is True and h["model"]["name"]
    write_jpeg(config.LIVE_FRAME)
    assert env.get("/api/health").json()["detector_running"] is True
    old = time.time() - 60
    os.utime(config.LIVE_FRAME, (old, old))
    assert env.get("/api/health").json()["detector_running"] is False


# ------------------------------------------------------------------ incidents
def test_incident_list_pagination_and_filters(env):
    page1 = env.get("/api/incidents", params={"limit": 2}).json()
    assert page1["total"] == 6 and [i["track_id"] for i in page1["items"]] == [8, 7]
    page2 = env.get("/api/incidents", params={"limit": 2, "before": page1["next_before"]}).json()
    assert [i["track_id"] for i in page2["items"]] == [5, 3]
    page3 = env.get("/api/incidents", params={"limit": 2, "offset": 4}).json()
    assert [i["type"] for i in page3["items"]] == ["no_helmet", "no_helmet"]

    item = page1["items"][1]
    assert item["label"] == "Fall" and item["severity"] == "critical" and item["status"] == "open"
    assert item["snapshot"] is None                              # file missing: no broken link
    assert page1["items"][0]["fake"] is True

    def ids(**params):
        return [i["id"] for i in env.get("/api/incidents", params=params).json()["items"]]
    assert len(ids(type="zone,fall")) == 3
    assert len(ids(camera="cam2")) == 1
    assert len(ids(date=YESTERDAY.isoformat())) == 1
    assert len(ids(date_from=YESTERDAY.isoformat(), date_to=YESTERDAY.isoformat())) == 1
    assert len(ids(q="#3")) == 2
    asc = env.get("/api/incidents", params={"sort": "ts", "order": "asc"}).json()["items"]
    assert asc[0]["ts"].startswith(YESTERDAY.isoformat())
    assert env.get("/api/incidents", params={"type": "helmet"}).status_code == 400
    assert env.get("/api/incidents", params={"sort": "evil; DROP TABLE"}).status_code == 400
    assert env.get("/api/incidents", params={"limit": 0}).status_code == 422


def test_incident_detail_and_neighbours(env):
    first = env.get("/api/incidents", params={"sort": "id", "order": "asc"}).json()["items"][0]
    d = env.get(f"/api/incidents/{first['id']}").json()
    assert d["prev_id"] is None and d["next_id"] == first["id"] + 1
    assert d["snapshot"].startswith("/api/snapshots/")
    assert env.get("/api/incidents/99999").status_code == 404


def test_status_workflow_does_not_touch_violations_table(env):
    columns_before = sqlite3.connect(config.DB_PATH).execute("PRAGMA table_info(violations)").fetchall()
    vid = env.get("/api/incidents", params={"type": "zone", "camera": "cam2"}).json()["items"][0]["id"]
    r = env.post(f"/api/incidents/{vid}/status", json={"status": "acknowledged", "note": "Spoke to worker"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged" and r.json()["note"] == "Spoke to worker"
    r = env.post(f"/api/incidents/{vid}/status", json={"status": "resolved", "note": "Barrier fixed"})
    assert r.json()["status"] == "resolved" and r.json()["status_updated_at"]
    assert env.get("/api/summary").json()["open_incidents"] == 4
    assert [i["id"] for i in env.get("/api/incidents", params={"status": "resolved"}).json()["items"]] == [vid]
    assert env.post(f"/api/incidents/{vid}/status", json={"status": "done"}).status_code == 400
    assert env.post(f"/api/incidents/{vid}/status", json={"status": "open", "note": "x" * 501}).status_code == 400
    assert env.post("/api/incidents/99999/status", json={"status": "resolved"}).status_code == 404
    conn = sqlite3.connect(config.DB_PATH)
    assert conn.execute("PRAGMA table_info(violations)").fetchall() == columns_before
    assert conn.execute("SELECT status, note FROM incident_status WHERE violation_id = ?", (vid,)).fetchone() == \
        ("resolved", "Barrier fixed")


def test_csv_download(env):
    r = env.get("/api/incidents.csv", params={"date": TODAY.isoformat()})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("id,time,camera,worker,type")
    assert len(lines) == 6 and "yes" in lines[1]                   # newest row is sample data


# ------------------------------------------------------------------ snapshots and live frame
def test_snapshots_are_served_safely(env):
    r = env.get("/api/snapshots/c_5_zone.jpg")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    thumb = env.get("/api/snapshots/c_5_zone.jpg", params={"w": 160})
    assert thumb.status_code == 200 and len(thumb.content) < len(r.content)
    assert cv2.imdecode(np.frombuffer(thumb.content, np.uint8), 1).shape[1] == 160
    secret = os.path.join(os.path.dirname(config.SNAP_DIR), "secret.jpg")
    write_jpeg(secret)
    for bad in ("..%2Fsecret.jpg", "%2E%2E%2Fsecret.jpg", "..%5Csecret.jpg", "secret.txt", "latest.jpg"):
        assert env.get(f"/api/snapshots/{bad}").status_code == 404, bad
    assert env.get("/api/snapshots/../secret.jpg").status_code == 404


def test_frame_and_mjpeg_stream(env):
    assert env.get("/api/frame").status_code == 404                   # main.py not running yet
    write_jpeg(config.LIVE_FRAME, value=10)

    def replace_frame():
        time.sleep(0.4)
        write_jpeg(config.LIVE_FRAME + ".tmp.jpg", value=200)
        os.replace(config.LIVE_FRAME + ".tmp.jpg", config.LIVE_FRAME)

    threading.Thread(target=replace_frame).start()
    with env.stream("GET", "/api/stream/live", params={"frames": 2}) as r:
        assert r.headers["content-type"].startswith("multipart/x-mixed-replace")
        body = r.read()
    assert body.count(b"--frame\r\nContent-Type: image/jpeg") == 2
    assert env.get("/api/frame").content[:2] == b"\xff\xd8"


def test_frame_etag_answers_304_when_unchanged(env):
    write_jpeg(config.LIVE_FRAME, value=10)
    r = env.get("/api/frame")
    tag = r.headers["etag"]
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    again = env.get("/api/frame", headers={"If-None-Match": tag})
    assert again.status_code == 304 and again.content == b""
    later = time.time() + 5
    os.utime(config.LIVE_FRAME, (later, later))                       # main.py wrote a new frame
    assert env.get("/api/frame", headers={"If-None-Match": tag}).status_code == 200


def test_health_names_the_video_being_played(env):
    write_jpeg(config.LIVE_FRAME)
    with open(os.path.join(os.path.dirname(config.LIVE_FRAME), "detector.json"), "w") as f:
        json.dump({"source": "demo2.mp4", "camera": "cam1", "pid": 1}, f)
    assert env.get("/api/health").json()["source"] == "demo2.mp4"


def test_events_push_new_incidents(env):
    def add_incident():
        time.sleep(0.6)
        db.log_violation(ts(TODAY, datetime.now().strftime("%H:%M:%S")), "cam1", 42, "fall", "")
        db.close()

    threading.Thread(target=add_incident).start()
    with env.stream("GET", "/api/events", params={"duration": 2}) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        text = r.read().decode()
    assert "event: hello" in text and "event: health" in text
    incident = [b for b in text.split("\n\n") if "event: incident" in b]
    assert len(incident) == 1
    payload = json.loads(incident[0].split("data: ", 1)[1])
    assert payload["track_id"] == 42 and payload["severity"] == "critical"
    assert "event: summary" in text


# ------------------------------------------------------------------ zones
def test_zones_round_trip_and_validation(env):
    write_jpeg(config.LIVE_FRAME, w=1280, h=720)
    with open(config.ZONES_FILE, "w") as f:
        json.dump({"cam2": [[[1, 1], [50, 1], [50, 50]]]}, f)
    assert env.get("/api/zones/cam1").json() == {"camera": "cam1", "zones": [],
                                                 "frame": {"width": 1280, "height": 720}}
    good = [{"name": "Crane swing area", "points": [[100, 100], [400, 100], [400, 300], [100, 300]]}]
    r = env.put("/api/zones/cam1", json={"zones": good})
    assert r.status_code == 200 and r.json()["zones"] == good
    saved = json.load(open(config.ZONES_FILE))
    assert saved == {"cam2": [[[1, 1], [50, 1], [50, 50]]],           # other cameras kept
                     "cam1": [[[100, 100], [400, 100], [400, 300], [100, 300]]]}   # shared format
    assert json.load(open(config.ZONES_META_FILE)) == {"cam1": ["Crane swing area"]}

    bad = [{"name": "Two points", "points": [[1, 1], [5, 5]]},
           {"name": "Outside", "points": [[100, 100], [1500, 100], [100, 300]]},
           {"name": "Bow tie", "points": [[100, 100], [300, 300], [300, 100], [100, 300]]}]
    r = env.put("/api/zones/cam1", json={"zones": bad})
    assert r.status_code == 422 and len(r.json()["errors"]) == 3
    assert json.load(open(config.ZONES_FILE))["cam1"] == [good[0]["points"]]     # unchanged
    assert env.put("/api/zones/cam1", json={"zones": []}).json()["zones"] == []   # deleting all is allowed
    assert env.get("/api/zones/bad name").status_code == 400


# ------------------------------------------------------------------ settings
def test_settings_save_validate_reset_and_hide_token(env):
    with open(config.ENV_FILE, "w") as f:
        f.write("TELEGRAM_TOKEN=SECRET123:abc\nTELEGRAM_CHAT_ID=42\n")
    s = env.get("/api/settings")
    assert s.json()["values"] == config.DEFAULTS and s.json()["telegram_configured"] is True
    assert "SECRET123" not in s.text
    r = env.put("/api/settings", json={"values": {"PERSIST_SEC": 2.5, "LANGS": ["hi", "kn"],
                                                  "TELEGRAM_ENABLED": False}})
    assert r.status_code == 200 and r.json()["values"]["LANGS"] == ["hi", "kn"]
    assert json.load(open(config.SETTINGS_FILE)) == {"PERSIST_SEC": 2.5, "LANGS": ["hi", "kn"],
                                                     "TELEGRAM_ENABLED": False}
    r = env.put("/api/settings", json={"values": {"CONF": 5, "DB_PATH": "x.db", "LANGS": ["xx"]}})
    assert r.status_code == 422 and set(r.json()["errors"]) == {"CONF", "DB_PATH", "LANGS"}
    assert env.delete("/api/settings").json()["values"] == config.DEFAULTS
    assert not os.path.exists(config.SETTINGS_FILE)


def test_config_reads_settings_file_and_ignores_bad_values(env, monkeypatch):
    with open(config.SETTINGS_FILE, "w") as f:
        json.dump({"COOLDOWN_SEC": 30, "CONF": "high", "MODEL_PATH": "evil.pt"}, f)
    applied = config.load_settings_file()
    assert applied == {"COOLDOWN_SEC": 30.0}
    assert config.COOLDOWN_SEC == 30.0 and config.MODEL_PATH == "models/ppe.pt"
    with open(config.SETTINGS_FILE, "w") as f:
        f.write("{not json")
    assert config.load_settings_file() == {}                       # broken file: ignored, no crash


# ------------------------------------------------------------------ pages and empty database
def test_pages_and_unknown_api(env):
    for page in ("/", "/incidents", "/zones", "/reports", "/settings", "/styleguide"):
        r = env.get(page)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert env.get("/static/css/tokens.css").status_code == 200
    assert env.get("/static/fonts/InterVariable.woff2").content[:4] == b"wOF2"     # font is vendored
    # the pages load their files from a versioned path, so a browser never runs old cached code
    html = env.get("/").text
    assert '"/static/v-' in html and '"/static/js/' not in html
    versioned = html.split('src="')[-1].split('"')[0]                           # .../js/app.js
    r = env.get(versioned)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache" and b"import" in r.content
    r = env.get("/api/nothing-here")
    assert r.status_code == 404 and r.json()["detail"]


def test_empty_and_missing_database(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "new" / "site.db"))
    monkeypatch.setattr(config, "SNAP_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setattr(config, "LIVE_FRAME", str(tmp_path / "snapshots" / "latest.jpg"))
    with TestClient(app) as client:
        s = client.get("/api/summary").json()
        assert s["total"] == 0 and s["score"] == 100 and s["top_risks"]["most_frequent"] is None
        assert client.get("/api/incidents").json() == {"items": [], "total": 0, "limit": 50, "offset": 0,
                                                       "next_before": None}
        os.remove(config.DB_PATH)                                   # deleted while running
        assert client.get("/api/summary").status_code == 200
        assert client.get("/api/health").json()["database_ok"] is True


def test_fake_data_is_realistic_labelled_and_removable(env):
    import importlib
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    fake_data = importlib.import_module("fake_data")
    old = env.get("/api/incidents", params={"date_from": YESTERDAY.isoformat(), "limit": 500}).json()["items"]
    before, old_ids = len(old), {i["id"] for i in old}
    fake_data.add(60, seed=3)
    items = env.get("/api/incidents", params={"date_from": YESTERDAY.isoformat(), "limit": 500}).json()["items"]
    sample = [i for i in items if i["id"] not in old_ids]
    assert len(sample) == 60 and len(items) == before + 60 and all(i["fake"] for i in sample)
    assert {i["status"] for i in sample} >= {"open", "resolved"}            # older ones were handled
    assert all(i["snapshot"] for i in sample)
    assert all(i["ts"] <= datetime.now().strftime("%Y-%m-%d %H:%M:%S") for i in sample)   # nothing in the future
    assert fake_data.clear() == 61                                  # the 60 + the fixture's sample row
    conn = sqlite3.connect(config.DB_PATH)
    assert conn.execute("SELECT COUNT(*) FROM incident_status").fetchone()[0] == 0
    assert env.get("/api/incidents", params={"date_from": YESTERDAY.isoformat()}).json()["total"] == before - 1


def test_console_recognises_an_old_console_on_windows_netstat(monkeypatch):
    import subprocess
    from console import __main__ as start
    out = ("  Proto  Local Address          Foreign Address        State           PID\n"
           "  TCP    0.0.0.0:8000           0.0.0.0:0              LISTENING       4242\n"
           "  TCP    127.0.0.1:8000         127.0.0.1:50000        ESTABLISHED     4242\n"
           "  TCP    0.0.0.0:18000          0.0.0.0:0              LISTENING       77\n"
           "  TCP    [::]:8000              [::]:0                 LISTENING       4243\n")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: type("R", (), {"stdout": out})())
    assert start.listening_pids(8000) == {4242, 4243}


def test_phone_alert_types_can_be_chosen_in_settings(env):
    assert config.DEFAULTS["TELEGRAM_TYPES"] == ["no_helmet", "no_vest", "zone", "fall"]
    r = env.put("/api/settings", json={"values": {"TELEGRAM_TYPES": ["fall", "no_helmet"]}})
    assert r.status_code == 200 and r.json()["values"]["TELEGRAM_TYPES"] == ["no_helmet", "fall"]
    bad = env.put("/api/settings", json={"values": {"TELEGRAM_TYPES": ["no_gloves"]}})
    assert bad.status_code == 422 and "TELEGRAM_TYPES" in bad.json()["errors"]
