"""Tests for db.py: concurrent writes, counts, safety score, clear_all, never raising."""
import os
import sys
import threading
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import db      # noqa: E402

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "SNAP_DIR", str(tmp_path / "snapshots"))
    db.close()
    db.init_db()
    yield
    db.close()


def ts(day, hms="10:00:00"):
    return f"{day.isoformat()} {hms}"


def test_concurrent_writes_from_five_threads():
    errors = []

    def writer(worker):
        try:
            for i in range(200):
                db.log_violation(ts(TODAY), "cam1", worker, "no_helmet", f"snap_{worker}_{i}.jpg")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=writer, args=(w,)) for w in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert db.counts_today()["no_helmet"] == 1000
    assert len(db.get_recent(2000)) == 1000
    ids = [r["id"] for r in db.get_recent(2000)]
    assert len(set(ids)) == 1000                      # every row got its own id


def test_counts_per_day_and_camera():
    db.log_violation(ts(TODAY), "cam1", 1, "no_helmet", "a.jpg")
    db.log_violation(ts(TODAY), "cam1", 1, "no_vest", "b.jpg")
    db.log_violation(ts(TODAY), "cam2", 2, "zone", "c.jpg")
    db.log_violation(ts(YESTERDAY), "cam1", 3, "fall", "d.jpg")
    assert db.counts_today() == {"no_helmet": 1, "no_vest": 1, "zone": 1, "fall": 0}
    assert db.counts_today("cam1") == {"no_helmet": 1, "no_vest": 1, "zone": 0, "fall": 0}
    assert db.counts_for_date(YESTERDAY) == {"no_helmet": 0, "no_vest": 0, "zone": 0, "fall": 1}
    assert db.counts_for_date(YESTERDAY.isoformat(), "cam2")["fall"] == 0   # string dates work too
    assert db.counts_for_date("2000-01-01") == {"no_helmet": 0, "no_vest": 0, "zone": 0, "fall": 0}


def test_safety_score_formula_and_minimum():
    assert db.safety_score(TODAY) == 100                       # no violations
    db.log_violation(ts(TODAY), "cam1", 1, "no_vest", "")      # -2
    db.log_violation(ts(TODAY), "cam1", 1, "no_helmet", "")    # -3
    db.log_violation(ts(TODAY), "cam1", 1, "zone", "")         # -5
    db.log_violation(ts(TODAY), "cam1", 1, "fall", "")         # -10
    expected = 100 - sum(config.SCORE_PENALTY.values())
    assert db.safety_score(TODAY) == expected == 80
    for _ in range(10):
        db.log_violation(ts(TODAY), "cam2", 2, "fall", "")
    assert db.safety_score(TODAY) == 0                         # never below 0
    assert db.safety_score(TODAY, camera="cam1") == 80
    assert db.safety_score(YESTERDAY) == 100


def test_clear_all():
    for i in range(3):
        db.log_violation(ts(TODAY), "cam1", i, "zone", "")
    assert db.clear_all() == 3
    assert db.get_recent() == []
    assert db.counts_today()["zone"] == 0


def test_never_raises_when_database_cannot_open(tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("x")                                     # a file where a folder should be
    db.close()
    monkeypatch.setattr(config, "DB_PATH", str(blocker / "sub" / "x.db"))
    db.init_db()
    db.log_violation(ts(TODAY), "cam1", 1, "zone", "")
    assert db.get_recent() == []
    assert db.counts_today() == {"no_helmet": 0, "no_vest": 0, "zone": 0, "fall": 0}
    assert db.safety_score(TODAY) == 100
    assert db.clear_all() == 0
