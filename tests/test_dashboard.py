"""Tests for dashboard.py: the data helpers, and the real page run headless with Streamlit's AppTest."""
import os
import sqlite3
import sys
from datetime import date, timedelta

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import config     # noqa: E402
import dashboard  # noqa: E402
import db         # noqa: E402
import fake_data  # noqa: E402

TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "SNAP_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setattr(config, "LIVE_FRAME", str(tmp_path / "snapshots" / "latest.jpg"))
    monkeypatch.setattr(config, "REFRESH_SEC", 0)          # no auto-refresh component in tests
    db.close()
    yield tmp_path
    db.close()


def run_page():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "dashboard.py"), default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


# ---------------------------------------------------------------- helpers
def test_score_levels_and_formula():
    assert dashboard.score({"no_helmet": 0, "no_vest": 0, "zone": 0, "fall": 0}) == 100
    assert dashboard.score({"no_helmet": 1, "no_vest": 1, "zone": 1, "fall": 1}) == 80
    assert dashboard.score({"fall": 20}) == 0
    assert dashboard.score_level(80) == "good"
    assert dashboard.score_level(79) == "warn" and dashboard.score_level(50) == "warn"
    assert dashboard.score_level(49) == "bad"


def test_counts_hourly_and_readable_table():
    df = pd.DataFrame({"id": [1, 2, 3], "ts": [f"{TODAY} 09:15:00", f"{TODAY} 09:40:00", f"{YESTERDAY} 14:00:00"],
                       "camera": ["cam1"] * 3, "track_id": [7, 8, 9], "type": ["zone", "fall", "zone"],
                       "snapshot": ["", "", ""]})
    assert dashboard.counts(df, TODAY) == {"no_helmet": 0, "no_vest": 0, "zone": 1, "fall": 1}
    h = dashboard.hourly(df, TODAY)
    assert len(h) == 24 and h[9] == 2 and h.sum() == 2
    t = dashboard.readable(df)
    assert list(t.columns) == ["Time", "Camera", "Worker", "Violation"]
    assert t.iloc[0].tolist() == ["09:15:00", "cam1", "#7", "Danger zone"]


def test_is_complete_jpeg():
    assert dashboard.is_complete_jpeg(b"\xff\xd8 image data \xff\xd9")
    assert not dashboard.is_complete_jpeg(b"\xff\xd8 half written")
    assert not dashboard.is_complete_jpeg(b"")


def test_query_retries_once_when_locked(sandbox, monkeypatch):
    db.init_db()
    db.log_violation(f"{TODAY} 10:00:00", "cam1", 1, "zone", "")
    db.close()
    real_connect, calls = sqlite3.connect, []

    def flaky_connect(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(dashboard.sqlite3, "connect", flaky_connect)
    rows = dashboard.load_rows([TODAY])
    assert len(calls) == 2 and len(rows) == 1


def test_read_only_connection_cannot_write(sandbox):
    db.init_db()
    db.close()
    with pytest.raises(Exception):
        dashboard.query("INSERT INTO violations (type) VALUES ('x')")


# ---------------------------------------------------------------- the page
def test_page_with_empty_database(sandbox):
    at = run_page()                                          # database file does not even exist
    assert at.title[0].value == "SiteGuard – Supervisor Dashboard"
    assert config.SITE_NAME in at.caption[0].value
    assert "100" in at.markdown[0].value                     # score card
    assert [m.value for m in at.metric] == ["0"] * 5


def test_page_with_fake_data_and_missing_images(sandbox):
    fake_data.add(40, seed=1)
    db.log_violation(f"{TODAY} 23:59:58", "cam9", 99, "fall", "snapshots/does_not_exist.jpg")
    db.close()
    at = run_page()
    metrics = {m.label: int(m.value) for m in at.metric}
    expected = db.counts_today()
    assert metrics["Missing helmet"] == expected["no_helmet"]
    assert metrics["Falls"] == expected["fall"]
    assert metrics["Violations today"] == sum(expected.values())
    assert str(db.safety_score(date.today())) in at.markdown[0].value
    assert any("Image missing" in w.value for w in at.warning)          # the missing snapshot
    assert "cam9" in at.sidebar.selectbox[0].options


def test_fake_data_clear_keeps_real_rows(sandbox):
    db.log_violation(f"{TODAY} 08:00:00", "cam1", 1, "zone", "snapshots/real.jpg")
    fake_data.add(40, seed=2)
    assert len(db.get_recent(100)) == 41
    db.close()
    assert fake_data.clear() == 40
    rows = db.get_recent(100)
    assert [r["snapshot"] for r in rows] == ["snapshots/real.jpg"]
    assert not [f for f in os.listdir(config.SNAP_DIR) if f.startswith("fake_")]
