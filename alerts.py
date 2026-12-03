"""Alerts (owner: Yashwanth).

alert(violation, frame, camera) is called by main.py for every confirmed
violation. It must never slow down the video loop, so it only copies the
frame and puts work into queues. Three background threads do the work:

  1. record worker:   saves a snapshot JPG and a database row (every alert)
  2. sound worker:    plays siren.wav, then the voice clips in each language,
                      config.ALARM_REPEAT times. Violations that happen together
                      (no helmet AND no vest) make ONE alarm naming all of them;
                      one found while an alarm plays joins its next round. In the
                      config.ALARM_GAP_SEC after an alarm, nothing new is sounded.
  3. Telegram worker: sends the snapshot to a phone for config.TELEGRAM_TYPES
                      (failed sends are retried every 60 s, at most 20 kept)

No sound card, no pygame, no internet, no .env? Each part just switches
itself off with one message and the rest keeps working.
"""
import os
import queue
import threading
import time
from collections import deque
from datetime import datetime

import cv2

import config
import db

try:
    import requests
except ImportError:                                   # Telegram is optional
    requests = None

LABELS = {"no_helmet": "NO HELMET", "no_vest": "NO VEST", "zone": "DANGER ZONE", "fall": "FALL"}
KINDS = {"no_helmet": "helmet", "no_vest": "vest", "zone": "zone", "fall": "fall"}   # type -> audio file name

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

_record_q = queue.Queue()             # (violation, frame, camera, time)
_sound_lock = threading.Lock()
_sound_wake = threading.Event()       # set when there is something to play
_sound_kinds = []                     # kinds for the alarm that is waiting or playing, e.g. ["helmet", "vest"]
_telegram_q = queue.Queue()           # (snapshot path, caption)
_retry = deque(maxlen=config.TELEGRAM_RETRY_MAX)   # failed Telegram sends

_start_lock = threading.Lock()
_started = False

_sound_ready = None   # None = not tried yet, True = working, False = no sound
_sounds = {}          # clip name -> pygame Sound (only while an alarm plays)
_missing_warned = False   # the "missing voice clips" warning was printed
_playing = False      # True while the sound worker is playing an alert
_quiet_until = 0.0    # no new alarm sound before this time (config.ALARM_GAP_SEC after the last one)
_telegram = None      # None = not read yet, False = not configured, (token, chat_id) = ready
_telegram_down = False   # True after a failed send, so we print only one message


# ------------------------------------------------------------------ the contract
def alert(violation, frame, camera="cam1"):
    """Contract: handle one confirmed violation without blocking the video loop."""
    try:
        _start_workers()
        _record_q.put((violation, frame.copy(), camera, datetime.now()))
        if config.SOUND_ENABLED:
            _queue_sound(KINDS.get(violation["type"], violation["type"]))
    except Exception as e:  # noqa: BLE001
        print(f"[alerts] error: {e}")


def flush(timeout=10.0):
    """Wait until every snapshot and database row has been written (for tests and
    for main.py before it exits). Returns True if everything was written in time."""
    end = time.time() + timeout
    while time.time() < end:
        if _record_q.unfinished_tasks == 0:
            return True
        time.sleep(0.02)
    return False


def _start_workers():
    global _started
    with _start_lock:
        if not _started:
            for target in (_record_worker, _sound_worker, _telegram_worker):
                threading.Thread(target=target, daemon=True, name=target.__name__).start()
            _started = True


# ------------------------------------------------------------------ snapshot + database
def _save_snapshot(violation, frame, when):
    os.makedirs(config.SNAP_DIR, exist_ok=True)
    x1, y1, x2, y2 = violation["box"]
    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 3)
    cv2.putText(frame, f"{LABELS.get(violation['type'], violation['type'])}  ID {violation['track_id']}",
                (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    stamp = when.strftime("%Y%m%d_%H%M%S_%f")[:-3]          # milliseconds: names never clash
    name = f"{stamp}_{violation['track_id']}_{violation['type']}.jpg"
    path = os.path.join(config.SNAP_DIR, name).replace("\\", "/")
    cv2.imwrite(path, frame)
    return path


def caption(violation, camera, when):
    """Telegram caption, e.g. 'DANGER ZONE – Worker 7 – cam1 – 14:03:22'."""
    label = LABELS.get(violation["type"], violation["type"])
    return f"{label} – Worker {violation['track_id']} – {camera} – {when:%H:%M:%S}"


def _record_worker():
    while True:
        violation, frame, camera, when = _record_q.get()
        try:
            path = _save_snapshot(violation, frame, when)
            db.log_violation(when.strftime("%Y-%m-%d %H:%M:%S"), camera,
                             violation["track_id"], violation["type"], path)
            print(f"[ALERT] {LABELS.get(violation['type'])} - worker {violation['track_id']} - {camera} -> {path}")
            if config.TELEGRAM_ENABLED and violation["type"] in config.TELEGRAM_TYPES:
                _telegram_q.put((path, caption(violation, camera, when)))
        except Exception as e:  # noqa: BLE001
            print(f"[alerts] could not record alert: {e}")
        finally:
            _record_q.task_done()


# ------------------------------------------------------------------ sound
def clip_names():
    """Every clip we try to load: siren + one per kind and language."""
    return ["siren"] + [f"{k}_{lang}" for k in ("helmet", "vest", "zone", "fall") for lang in config.LANGS]


def _open_sound():
    """Open pygame's mixer and load the clips for one alarm. Returns pygame, or None if there is
    no sound. The mixer is closed again after every alarm (_close_sound): an open mixer keeps an
    audio thread busy all the time, which made YOLO (and the video) run at a third of its speed."""
    global _sound_ready, _missing_warned
    if _sound_ready is False:
        return None
    try:
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame
        pygame.mixer.init()
    except Exception as e:  # noqa: BLE001  no pygame, or no audio device
        print(f"[alerts] sound disabled ({e}). Alerts continue without sound.")
        _sound_ready = False
        return None
    missing = []
    for name in clip_names():
        path = os.path.join(config.AUDIO_DIR, name + ".wav")
        if not os.path.exists(path):
            missing.append(name + ".wav")
            continue
        try:
            _sounds[name] = pygame.mixer.Sound(path)
        except Exception as e:  # noqa: BLE001  broken file
            print(f"[alerts] could not load {path}: {e}")
    if missing and not _missing_warned:
        print(f"[alerts] WARNING: missing voice clips in {config.AUDIO_DIR}/: {', '.join(missing)}. "
              f"Run: python scripts/make_placeholder_audio.py")
        _missing_warned = True
    _sound_ready = True
    return pygame


def _close_sound(pygame):
    _sounds.clear()
    try:
        pygame.mixer.quit()
    except Exception:  # noqa: BLE001
        pass


def _play(name):
    """Play one preloaded clip and wait until it finishes. Missing clips are skipped."""
    snd = _sounds.get(name)
    if snd is None:
        return
    channel = snd.play()
    end = time.time() + snd.get_length() + 1.0          # never wait forever
    while channel is not None and channel.get_busy() and time.time() < end:
        time.sleep(0.05)


KIND_ORDER = ["fall", "zone", "helmet", "vest"]   # most urgent first when one alarm names several


def _queue_sound(kind):
    """Add a kind to the alarm that is waiting or playing, so violations that happen together give
    ONE alarm naming all of them (no helmet AND no vest), not two alarms one after the other.
    In the quiet time after an alarm nothing new is sounded (it is still recorded and shown)."""
    with _sound_lock:
        if not (_playing or _sound_kinds) and time.time() < _quiet_until:
            return
        if kind not in _sound_kinds:
            _sound_kinds.append(kind)
            _sound_kinds.sort(key=lambda k: KIND_ORDER.index(k) if k in KIND_ORDER else len(KIND_ORDER))
    _sound_wake.set()


def _kinds_now():
    with _sound_lock:
        return list(_sound_kinds)


def _sound_worker():
    global _playing, _quiet_until
    while True:
        _sound_wake.wait()
        _playing = True
        time.sleep(config.ALARM_GATHER_SEC)       # violations found together arrive within moments
        pygame = None
        try:
            pygame = _open_sound()
            if pygame:
                for n in range(max(1, int(config.ALARM_REPEAT))):   # siren + every language, N times,
                    if n:                                           # so workers do not miss it
                        time.sleep(config.ALARM_REPEAT_PAUSE)
                    kinds = _kinds_now()          # a violation found meanwhile joins the next round
                    _play("siren")
                    for lang in config.LANGS:
                        for kind in kinds:
                            _play(f"{kind}_{lang}")
        except Exception as e:  # noqa: BLE001
            print(f"[alerts] sound error: {e}")
        finally:
            if pygame:
                _close_sound(pygame)
            with _sound_lock:
                _sound_kinds.clear()
                _sound_wake.clear()
                _quiet_until = time.time() + config.ALARM_GAP_SEC
                _playing = False


def sound_busy():
    """True while an alert sound is playing or waiting to play."""
    return _playing or bool(_sound_kinds)


# ------------------------------------------------------------------ Telegram
def _telegram_config():
    """(token, chat_id) from .env, or False if not set. Read once."""
    global _telegram
    if _telegram is None:
        env = config.ENV_FILE if os.path.isabs(config.ENV_FILE) else os.path.join(PROJECT_DIR, config.ENV_FILE)
        try:
            from dotenv import load_dotenv
            load_dotenv(env)
        except ImportError:
            pass
        token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        if requests is None:
            print("[alerts] Telegram disabled: the 'requests' package is not installed.")
            _telegram = False
        elif token and chat:
            print("[alerts] Telegram enabled")
            _telegram = (token, chat)
        else:
            print("[alerts] Telegram not configured (TELEGRAM_TOKEN / TELEGRAM_CHAT_ID not in .env): skipping")
            _telegram = False
    return _telegram


def _send_photo(path, text):
    """Send one photo. Returns True when done (sent, or not worth retrying), False to retry later."""
    global _telegram_down
    cfg = _telegram_config()
    if not cfg:
        return True
    if not os.path.exists(path):
        return True                                       # snapshot was deleted: nothing to send
    token, chat = cfg
    try:
        with open(path, "rb") as f:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                              data={"chat_id": chat, "caption": text}, files={"photo": f},
                              timeout=config.TELEGRAM_TIMEOUT)
        if r.status_code == 200:
            if _telegram_down:
                print("[alerts] Telegram is working again")
            _telegram_down = False
            return True
        if r.status_code in (400, 401, 403, 404):         # wrong token or chat id: retrying will not help
            print(f"[alerts] Telegram refused the photo (HTTP {r.status_code}): check TELEGRAM_TOKEN and "
                  f"TELEGRAM_CHAT_ID in .env")
            return True
        raise RuntimeError(f"HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001  no internet, timeout, server error
        if not _telegram_down:
            print(f"[alerts] Telegram send failed ({type(e).__name__}); will retry every "
                  f"{config.TELEGRAM_RETRY_SEC:.0f} s")
        _telegram_down = True
        return False


def _retry_failed():
    """Try the failed sends again, oldest first; stop at the first failure (still offline)."""
    for _ in range(len(_retry)):
        item = _retry.popleft()
        if not _send_photo(*item):
            _retry.appendleft(item)
            break


def _telegram_worker():
    last_retry = time.time()
    while True:
        try:
            item = _telegram_q.get(timeout=1.0)
        except queue.Empty:
            item = None
        if item is not None:
            try:
                if not _send_photo(*item):
                    _retry.append(item)               # deque(maxlen=20) drops the oldest when full
            except Exception as e:  # noqa: BLE001
                print(f"[alerts] Telegram error: {e}")
            finally:
                _telegram_q.task_done()
        if _retry and time.time() - last_retry >= config.TELEGRAM_RETRY_SEC:
            last_retry = time.time()
            try:
                _retry_failed()
            except Exception as e:  # noqa: BLE001
                print(f"[alerts] Telegram retry error: {e}")


def reset():
    """Forget sound/Telegram state so it is set up again (used by tests)."""
    global _sound_ready, _telegram, _telegram_down, _quiet_until, _missing_warned
    _sound_ready, _telegram, _telegram_down, _quiet_until, _missing_warned = None, None, False, 0.0, False
    _sounds.clear()
    _retry.clear()


if __name__ == "__main__":
    # Self-test: one alert of each type on a test frame, in a temporary folder.
    import tempfile

    import numpy as np

    tmp = tempfile.mkdtemp()
    config.DB_PATH = os.path.join(tmp, "selftest.db")
    config.SNAP_DIR = os.path.join(tmp, "snapshots")
    db.init_db()
    frame = np.full((720, 1280, 3), 90, np.uint8)
    for i, vtype in enumerate(("no_helmet", "no_vest", "zone", "fall")):
        t0 = time.perf_counter()
        alert({"track_id": 7 + i, "type": vtype, "box": (100, 100, 200, 400)}, frame, "cam1")
        print(f"alert({vtype}) returned in {1000 * (time.perf_counter() - t0):.1f} ms")
    print("all rows written:", flush(10))
    print("rows:", [(r["track_id"], r["type"]) for r in db.get_recent()])
    print(f"Playing the first alert sound (siren + each language, {int(config.ALARM_REPEAT)} times), "
          "if a speaker is available...")
    end = time.time() + 90
    while sound_busy() and time.time() < end:
        time.sleep(0.1)
    found = [c for c in clip_names() if os.path.exists(os.path.join(config.AUDIO_DIR, c + ".wav"))]
    print(f"sound working: {_sound_ready}, clips found: {found}")
    print("alerts self-test done. Files in", tmp)
