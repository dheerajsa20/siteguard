"""Tests for alerts.py with a fake pygame and a fake Telegram (no speaker, no internet needed)."""
import os
import sqlite3
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import alerts                  # noqa: E402
import config                  # noqa: E402
import db                      # noqa: E402
import make_placeholder_audio  # noqa: E402

FRAME = np.full((720, 1280, 3), 90, np.uint8)


def violation(vtype, tid=7):
    return {"track_id": tid, "type": vtype, "box": (100, 100, 200, 400)}


class FakeSound:
    """Pretends to play for `length` seconds."""
    played = []
    length = 0.3

    def __init__(self, path):
        self.name = os.path.splitext(os.path.basename(path))[0]

    def play(self):
        FakeSound.played.append(self.name)
        end = time.time() + self.length
        return SimpleNamespace(get_busy=lambda: time.time() < end)

    def get_length(self):
        return self.length


def fake_pygame():
    return SimpleNamespace(mixer=SimpleNamespace(init=lambda: None, quit=lambda: None, Sound=FakeSound))


def wait_until(condition, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    wait_until(lambda: not alerts.sound_busy())            # let sounds from earlier tests finish
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "SNAP_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setattr(config, "AUDIO_DIR", str(tmp_path / "audio"))
    monkeypatch.setattr(config, "SOUND_ENABLED", True)
    monkeypatch.setattr(config, "ALARM_REPEAT", 1)          # one round per alarm, unless a test says otherwise
    monkeypatch.setattr(config, "ALARM_GATHER_SEC", 0.1)
    monkeypatch.setattr(config, "TELEGRAM_RETRY_SEC", 3600)  # no automatic retries during tests
    monkeypatch.setitem(sys.modules, "pygame", fake_pygame())   # never play real sounds in tests
    db.close()
    db.init_db()
    alerts.reset()
    alerts._telegram = False                                # Telegram off unless a test turns it on
    FakeSound.played = []
    yield tmp_path
    alerts.flush(5)
    wait_until(lambda: alerts._telegram_q.unfinished_tasks == 0, 5)
    alerts.reset()
    db.close()


def test_alert_returns_immediately_while_sound_is_playing(monkeypatch):
    monkeypatch.setitem(sys.modules, "pygame", fake_pygame())
    make_placeholder_audio.main(["--out", config.AUDIO_DIR])
    times = []
    for i in range(10):
        t0 = time.perf_counter()
        alerts.alert(violation("no_helmet", tid=i), FRAME, "cam1")
        times.append(time.perf_counter() - t0)
        time.sleep(0.01)
    assert max(times) < 0.02, times                         # under 20 ms each
    assert alerts.sound_busy()                              # sound is still "playing"
    assert wait_until(lambda: not alerts.sound_busy())
    # one alert played, at most one more was waiting; the rest were skipped
    clips_per_alert = 1 + len(config.LANGS)
    assert len(FakeSound.played) in (clips_per_alert, 2 * clips_per_alert)
    assert FakeSound.played[:clips_per_alert] == ["siren"] + [f"helmet_{lang}" for lang in config.LANGS]


def test_snapshot_and_database_row_are_created():
    alerts.alert(violation("zone"), FRAME, "cam2")
    assert alerts.flush(5)
    with sqlite3.connect(config.DB_PATH) as c:
        rows = c.execute("SELECT ts, camera, track_id, type, snapshot FROM violations").fetchall()
    assert len(rows) == 1
    ts, camera, tid, vtype, snap = rows[0]
    time.strptime(ts, "%Y-%m-%d %H:%M:%S")
    assert (camera, tid, vtype) == ("cam2", 7, "zone")
    assert os.path.exists(snap) and snap.endswith("_7_zone.jpg")


def test_telegram_only_for_configured_types(monkeypatch):
    calls = []

    def fake_post(url, data=None, files=None, timeout=None):
        calls.append((url, data, timeout))
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(alerts.requests, "post", fake_post)
    alerts._telegram = ("TOKEN", "CHAT")
    # default: every kind of violation goes to the phone, missing helmet / vest included
    alerts.alert(violation("no_helmet"), FRAME, "cam1")
    assert alerts.flush(5)
    assert wait_until(lambda: len(calls) == 1 and alerts._telegram_q.unfinished_tasks == 0)
    assert calls[0][1]["caption"].startswith("NO HELMET – Worker 7 – cam1 – ")
    # a type switched off in Settings is not sent
    calls.clear()
    monkeypatch.setattr(config, "TELEGRAM_TYPES", ["zone", "fall"])
    alerts.alert(violation("no_vest"), FRAME, "cam1")
    alerts.alert(violation("zone"), FRAME, "cam1")
    assert alerts.flush(5)
    assert wait_until(lambda: alerts._telegram_q.unfinished_tasks == 0)
    assert len(calls) == 1                                   # zone only, not no_vest
    url, data, timeout = calls[0]
    assert url == "https://api.telegram.org/botTOKEN/sendPhoto"
    assert data["chat_id"] == "CHAT"
    assert data["caption"].startswith("DANGER ZONE – Worker 7 – cam1 – ")
    assert timeout == config.TELEGRAM_TIMEOUT


def test_failed_telegram_sends_wait_in_small_retry_queue(monkeypatch):
    def offline(*args, **kwargs):
        raise alerts.requests.ConnectionError("no internet")

    monkeypatch.setattr(alerts.requests, "post", offline)
    alerts._telegram = ("TOKEN", "CHAT")
    for i in range(25):
        alerts.alert(violation("fall", tid=i), FRAME, "cam1")
    assert alerts.flush(10)
    assert wait_until(lambda: alerts._telegram_q.unfinished_tasks == 0)
    assert len(alerts._retry) == config.TELEGRAM_RETRY_MAX == 20
    # when the internet is back, a retry sends them all
    sent = []
    monkeypatch.setattr(alerts.requests, "post", lambda *a, **k: sent.append(1) or SimpleNamespace(status_code=200))
    alerts._retry_failed()
    assert len(sent) == 20 and len(alerts._retry) == 0


def test_telegram_settings_come_from_env_file(tmp_path, monkeypatch):
    for name in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)                             # restored to "not set" after the test
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_TOKEN=abc123\nTELEGRAM_CHAT_ID=42\n")
    monkeypatch.setattr(config, "ENV_FILE", str(env))
    alerts._telegram = None
    assert alerts._telegram_config() == ("abc123", "42")
    env.write_text("")                                       # no settings -> Telegram skipped
    for name in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"):
        os.environ.pop(name, None)
    alerts._telegram = None
    assert alerts._telegram_config() is False


def test_missing_clips_and_missing_pygame_never_crash(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "pygame", fake_pygame())   # pygame works, but audio/ is empty
    alerts.alert(violation("fall"), FRAME, "cam1")
    assert wait_until(lambda: alerts._sound_ready is not None and not alerts.sound_busy())
    assert alerts._sound_ready is True and FakeSound.played == []
    assert "missing voice clips" in capsys.readouterr().out

    alerts.reset()
    alerts._telegram = False
    monkeypatch.setitem(sys.modules, "pygame", None)             # "import pygame" now fails
    alerts.alert(violation("zone"), FRAME, "cam1")
    assert alerts.flush(5)
    assert wait_until(lambda: alerts._sound_ready is False)
    assert len(db.get_recent()) == 2                             # alerts still recorded


def test_alarm_sound_stays_quiet_for_the_gap(monkeypatch):
    """After an alarm sound, new alerts within ALARM_GAP_SEC are saved but not sounded,
    so the speaker never beeps non-stop when many alerts come in."""
    make_placeholder_audio.main(["--out", config.AUDIO_DIR])
    monkeypatch.setattr(config, "ALARM_GAP_SEC", 0.5)
    clips_per_alert = 1 + len(config.LANGS)
    alerts.alert(violation("zone", tid=1), FRAME, "cam1")
    assert wait_until(lambda: len(FakeSound.played) == clips_per_alert and not alerts.sound_busy())
    alerts.alert(violation("zone", tid=2), FRAME, "cam1")          # inside the quiet gap: no sound
    time.sleep(0.2)
    assert len(FakeSound.played) == clips_per_alert
    time.sleep(0.5)                                                # the gap is over
    alerts.alert(violation("zone", tid=3), FRAME, "cam1")
    assert wait_until(lambda: len(FakeSound.played) == 2 * clips_per_alert)
    assert alerts.flush(5)
    with sqlite3.connect(config.DB_PATH) as c:                     # every alert was still recorded
        assert c.execute("SELECT COUNT(*) FROM violations").fetchone()[0] == 3


def test_alarm_is_played_three_times_and_the_mixer_is_closed_after(monkeypatch):
    """Workers must not miss an alarm: siren + every language, ALARM_REPEAT times. Afterwards the
    mixer is closed: an open mixer kept an audio thread busy and slowed YOLO down to a third."""
    make_placeholder_audio.main(["--out", config.AUDIO_DIR])
    monkeypatch.setattr(config, "ALARM_REPEAT", 3)
    monkeypatch.setattr(config, "ALARM_REPEAT_PAUSE", 0.05)
    monkeypatch.setattr(FakeSound, "length", 0.05)
    state = {"open": 0, "closed": 0}
    pg = fake_pygame()
    pg.mixer.init = lambda: state.__setitem__("open", state["open"] + 1)
    pg.mixer.quit = lambda: state.__setitem__("closed", state["closed"] + 1)
    monkeypatch.setitem(sys.modules, "pygame", pg)
    alerts.alert(violation("no_helmet"), FRAME, "cam1")
    one_round = ["siren"] + [f"helmet_{lang}" for lang in config.LANGS]
    assert wait_until(lambda: len(FakeSound.played) == 3 * len(one_round) and not alerts.sound_busy())
    assert FakeSound.played == one_round * 3
    assert state == {"open": 1, "closed": 1}
    assert alerts._sounds == {}


def test_helmet_and_vest_together_make_one_alarm_naming_both(monkeypatch):
    """No helmet AND no vest at the same moment: one alarm (siren once per round) that says both,
    in each language, instead of two alarms played one after the other."""
    make_placeholder_audio.main(["--out", config.AUDIO_DIR])
    monkeypatch.setattr(config, "ALARM_REPEAT", 2)
    monkeypatch.setattr(config, "ALARM_REPEAT_PAUSE", 0.05)
    monkeypatch.setattr(FakeSound, "length", 0.05)
    alerts.alert(violation("no_vest", tid=1), FRAME, "cam1")
    alerts.alert(violation("no_helmet", tid=1), FRAME, "cam1")
    alerts.alert(violation("no_helmet", tid=2), FRAME, "cam1")    # same kind, another worker: said once
    one_round = ["siren"] + [f"{k}_{lang}" for lang in config.LANGS for k in ("helmet", "vest")]
    assert wait_until(lambda: len(FakeSound.played) >= 2 * len(one_round) and not alerts.sound_busy())
    assert FakeSound.played == one_round * 2


def test_violation_during_an_alarm_joins_its_next_round(monkeypatch):
    make_placeholder_audio.main(["--out", config.AUDIO_DIR])
    monkeypatch.setattr(config, "ALARM_REPEAT", 2)
    monkeypatch.setattr(config, "ALARM_REPEAT_PAUSE", 0.05)
    monkeypatch.setattr(FakeSound, "length", 0.1)
    alerts.alert(violation("zone", tid=1), FRAME, "cam1")
    assert wait_until(lambda: "siren" in FakeSound.played)
    alerts.alert(violation("fall", tid=2), FRAME, "cam1")         # found while round 1 plays
    assert wait_until(lambda: not alerts.sound_busy())
    first = ["siren"] + [f"zone_{lang}" for lang in config.LANGS]
    second = ["siren"] + [f"{k}_{lang}" for lang in config.LANGS for k in ("fall", "zone")]   # fall first
    assert FakeSound.played == first + second
