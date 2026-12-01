"""Shared settings for SiteGuard. Every module imports values from here.
Change a value here instead of hard-coding it in your own file."""

# --- Input ---------------------------------------------------------------
VIDEO_SOURCE = "videos/test1.mp4"   # a video file, 0 for webcam, or an rtsp:// URL
CAMERA = "cam1"                     # camera name used in zones.json and the database

# --- Detection (Vedh) ----------------------------------------------------
MODEL_PATH = "models/ppe.pt"        # our trained model: used for HELMETS and VESTS
# PEOPLE (and their IDs) come from a separate stock model trained on COCO, which has 260,000+
# labelled people. Our ppe.pt saw only ~2,600 site photos, so it finds people less reliably,
# and every missed person makes the tracker lose (and later re-number) that worker.
# Choices: "yolov8n.pt", "yolov8s.pt", "yolo11n.pt", "yolo11s.pt", "yolo11m.pt" (downloaded once on
# first run, needs internet, then works offline). "" = ppe.pt finds people too (the old way).
# Bigger is NOT always better for people (measured, see docs/AUDIT.md): pick with
#   python scripts/compare_people_models.py --source videos/your_video.mp4
PERSON_MODEL = ""
FALLBACK_MODEL = "yolov8n.pt"       # people only, used if PERSON_MODEL is "" and ppe.pt is missing
CONF = 0.4                          # minimum confidence for a helmet / vest detection
TRACKER = "siteguard_botsort.yaml"  # BoT-SORT + re-identification: a worker keeps the same ID
                                    # even after being lost for a while. Faster but less steady:
                                    # "siteguard_tracker.yaml" (ByteTrack)
TRACK_CONF = 0.1                    # weak person boxes still go to the tracker so IDs do not change
IMGSZ = 640                         # image size given to YOLO: the size the model was trained at
                                    # (480 is faster but misses small people)
FRAME_SKIP = 2                      # process every Nth frame

# Two-stage detection (like commercial PPE systems): the tracker follows people only; then every
# worker is cut out, resized to CROP_SIZE and checked for helmet/vest on that crop. Small, distant
# workers are judged on a 5-10x bigger picture, and no helmet/vest is lost in the tracker.
PPE_CROP_PASS = True                # False = full-frame detection only (faster)
CROP_SIZE = 320                     # size the worker crop is enlarged to
CROP_MAX_H = 100000                 # (no upper limit: every worker gets a crop)
CROP_MAX_PER_FRAME = 8              # at most this many workers per frame (closest first); others "unknown"
CROP_PAD = 0.15                     # margin around the worker box (fraction of its size)
CROP_CONF = 0.30                    # minimum confidence for helmet/vest found in a crop

# Our dataset's class names -> the contract's keys (case-insensitive).
# Add names here if Vedh's dataset uses different ones.
CLASS_MAP = {
    "person": "persons", "worker": "persons",
    "helmet": "helmets", "hardhat": "helmets", "hard-hat": "helmets",
    "vest": "vests", "safety vest": "vests", "safety-vest": "vests",
    "no-hardhat": "no_helmets", "no-helmet": "no_helmets", "head": "no_helmets",
    "no-safety vest": "no_vests", "no-vest": "no_vests",
}

# --- Rules (Dheeraj) -----------------------------------------------------
PERSIST_SEC = 3.0         # a PPE violation must last this long before an alert
ZONE_PERSIST_SEC = 0.5    # danger-zone entry must last this long
COOLDOWN_SEC = 60.0       # do not alert the same worker for the same thing again within this time
ALERT_SHOW_SEC = 5.0      # keep an alert's label (e.g. FALL) on the video for this long
FORGET_SEC = 10.0         # forget a worker ID not seen for this long
MIN_PERSON_HEIGHT = 60    # ignore people smaller than this (pixels): too far to judge PPE
HEAD_FRAC = 0.25          # top 25% of the person box is the head region
TORSO_FRAC = (0.25, 0.65) # 25%-65% of the box height is the torso region
VEST_MIN_OVERLAP = 0.30   # (old rule, no longer used)
VEST_MIN_INSIDE = 0.5     # a vest belongs to a worker if this share of the vest box lies on their body

# Evidence and voting (fewer false alarms):
# each frame says "wearing", "not wearing" or "unknown" (head cut off by the frame edge, hidden
# behind another worker, or worker too small to judge). An alert needs VOTE_RATIO of the usable
# frames in the last PERSIST_SEC seconds to say "not wearing".
ABSENCE_MIN_HEIGHT = 120  # a helmet/vest that is simply not seen counts as "not wearing" only for
                          # workers at least this tall; smaller ones need an explicit no-helmet/no-vest detection
VEST_ABSENCE_MIN_HEIGHT = 200  # same idea for vests: a vest that is simply not seen counts as missing only
                          # for workers at least this tall (the explicit "NO-Safety Vest" detection is
                          # much more reliable: precision 0.93 on the test set)
OCCLUSION_FRAC = 0.35     # head/torso this much covered by another worker -> "unknown"
EDGE_MARGIN = 4           # a worker box this close to the top edge has the head cut off -> "unknown"
VOTE_RATIO = 0.8          # share of usable frames that must say "not wearing"
VOTE_MIN_SAMPLES = 3      # at least this many usable frames in the window

# --- Alerts (Yashwanth) --------------------------------------------------
LANGS = ["kn", "hi"]      # voice alert languages, played in this order
                          # (later: add "ta" for Tamil and "or" for Odia, after recording the clips)
AUDIO_DIR = "audio"       # siren.wav and {helmet,vest,zone,fall}_{lang}.wav
SOUND_ENABLED = True      # False = no sound at all (e.g. in a quiet room)
TELEGRAM_TYPES = ["zone", "fall"]   # only these send a phone alert
TELEGRAM_ENABLED = True   # False = never send to Telegram (the token in .env is kept)
ENV_FILE = ".env"         # holds TELEGRAM_TOKEN and TELEGRAM_CHAT_ID (never commit it)
TELEGRAM_TIMEOUT = 10     # seconds to wait for Telegram before giving up
TELEGRAM_RETRY_SEC = 60   # retry failed Telegram sends this often
TELEGRAM_RETRY_MAX = 20   # keep at most this many failed sends (oldest dropped)

# --- Fall detection (Shantanu) -------------------------------------------
FALL_ANGLE_UPRIGHT = 30   # body angle from vertical (degrees) below this = upright
FALL_ANGLE_FALLEN = 60    # above this = lying
FALL_ASPECT_UPRIGHT = 0.8 # backup signal: box width/height below this = upright
FALL_ASPECT_FALLEN = 1.2  # above this = lying
FALL_DROP_SEC = 1.0       # upright -> lying must happen within this time (a fall is fast)
FALL_HOLD_SEC = 1.0       # ...and the worker must stay down at least this long
FALL_WINDOW_SEC = 3.0     # history kept per worker
FALL_FORGET_SEC = 10.0    # forget a worker not seen for this long
FALL_MIN_CROP_H = 40      # run pose only on crops at least this tall (pixels)
# MediaPipe 0.10.x (Python 3.11/3.12) needs no file; MediaPipe 1.x (Python 3.13) needs this model:
POSE_MODEL = "models/pose_landmarker_lite.task"
POSE_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
                  "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task")

# --- Storage ---------------------------------------------------------------
DB_PATH = "siteguard.db"
SNAP_DIR = "snapshots"
ZONES_FILE = "zones.json"
LIVE_FRAME = "snapshots/latest.jpg"   # main.py saves the current frame here LIVE_FPS times a second
LIVE_FPS = 5              # how often main.py saves the live frame (the web console streams it)
LIVE_JPEG_QUALITY = 80    # smaller = smaller files, faster to save and stream
LIVE_SHOW_ZONES = False   # draw zones into the live frame? The web console draws them itself;
                          # set True if you use the old Streamlit dashboard (dashboard.py)
ZONES_META_FILE = "zones_meta.json"   # zone names from the web console (zones.json keeps the points)

# --- Dashboard (Shashank) -------------------------------------------------
SITE_NAME = "Demo Construction Site, Bengaluru"   # shown under the dashboard title
SCORE_PENALTY = {"no_vest": 2, "no_helmet": 3, "zone": 5, "fall": 10}
SCORE_GOOD = 80           # safety score colours: green from here up,
SCORE_WARN = 50           # orange from here up, red below
LIVE_STALE_SEC = 120      # warn if the live view has not changed for this long
REFRESH_SEC = 5           # default dashboard refresh interval

# --- Web console (python -m console) ----------------------------------------
CONSOLE_PORT = 8000
DETECTOR_ALIVE_SEC = 5    # main.py counts as running if the live frame is newer than this
SETTINGS_FILE = "settings.json"   # values changed in the console's Settings screen

# --- Settings the web console may change --------------------------------------
# Only these names can be changed from the browser. Each has a type and allowed range.
LANG_NAMES = {"kn": "Kannada", "hi": "Hindi", "ta": "Tamil", "or": "Odia"}
EDITABLE = {
    "PERSIST_SEC": (float, 0.5, 30.0),
    "ZONE_PERSIST_SEC": (float, 0.0, 10.0),
    "COOLDOWN_SEC": (float, 5.0, 3600.0),
    "CONF": (float, 0.1, 0.95),
    "LANGS": (list, 1, len(LANG_NAMES)),      # 1 to 4 language codes, in playing order
    "TELEGRAM_ENABLED": (bool, None, None),
}
DEFAULTS = {name: globals()[name] for name in EDITABLE}   # the values written above


def clean_settings(values):
    """Check values from the browser or settings.json.
    Returns (clean, errors): clean has only valid, allowed names; errors explains the rest."""
    clean, errors = {}, {}
    for name, value in (values or {}).items():
        if name not in EDITABLE:
            errors[name] = "this setting cannot be changed here"
            continue
        kind, low, high = EDITABLE[name]
        if kind is bool:
            if not isinstance(value, bool):
                errors[name] = "must be true or false"
            else:
                clean[name] = value
        elif kind is float:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                errors[name] = "must be a number"
            elif not low <= value <= high:
                errors[name] = f"must be between {low:g} and {high:g}"
            else:
                clean[name] = float(value)
        else:  # list of languages
            if (not isinstance(value, list) or not low <= len(value) <= high
                    or any(v not in LANG_NAMES for v in value) or len(set(value)) != len(value)):
                errors[name] = f"choose 1 to {high} different languages from {', '.join(LANG_NAMES)}"
            else:
                clean[name] = list(value)
    return clean, errors


def load_settings_file(path=None):
    """Apply settings.json (written by the web console) on top of the values above.
    Bad or unknown values are ignored with a message, so a broken file never stops SiteGuard."""
    import json
    import os
    path = path or SETTINGS_FILE
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            clean, errors = clean_settings(json.load(f))
    except Exception as e:  # noqa: BLE001
        print(f"[config] ignoring {path}: {e}")
        return {}
    for name, problem in errors.items():
        print(f"[config] ignoring {name} in {path}: {problem}")
    globals().update(clean)
    return clean


load_settings_file()


if __name__ == "__main__":
    # Health check: python config.py  (run it before a demo)
    import glob
    import importlib
    import importlib.util
    import json
    import os
    import sys

    def ok(flag, text):
        print(f"  [{'OK' if flag else '!!'}] {text}")

    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    print(f"Python {sys.version.split()[0]}")
    for name in ("cv2", "numpy", "ultralytics", "lap", "shapely", "mediapipe", "pygame",
                 "streamlit", "streamlit_autorefresh", "pandas", "requests", "dotenv"):
        try:
            if name == "streamlit_autorefresh":       # importing it outside Streamlit prints a warning
                assert importlib.util.find_spec(name), "not installed"
            else:
                importlib.import_module(name)
            ok(True, f"package {name}")
        except Exception as e:  # noqa: BLE001
            ok(False, f"package {name}: {e}")
    ok(os.path.exists(MODEL_PATH), f"trained PPE model {MODEL_PATH}"
       + ("" if os.path.exists(MODEL_PATH) else " missing -> persons only, no helmet/vest checks"))
    people = PERSON_MODEL or (MODEL_PATH if os.path.exists(MODEL_PATH) else FALLBACK_MODEL)
    ok(os.path.exists(people), f"people model {people}"
       + ("" if os.path.exists(people) else " missing -> downloaded on first run (needs internet)"))
    ok(os.path.exists(POSE_MODEL), f"pose model {POSE_MODEL} (needed by MediaPipe 1.x only)")
    clips = ["siren"] + [f"{k}_{lang}" for k in ("helmet", "vest", "zone", "fall") for lang in LANGS]
    missing = [c for c in clips if not os.path.exists(os.path.join(AUDIO_DIR, c + ".wav"))]
    ok(not missing, f"voice clips in {AUDIO_DIR}/" + (f": missing {missing}" if missing else ""))
    try:
        with open(ZONES_FILE) as f:
            zones = json.load(f).get(CAMERA, [])
        ok(bool(zones), f"{len(zones)} danger zone(s) for {CAMERA} in {ZONES_FILE}")
    except Exception as e:  # noqa: BLE001
        ok(False, f"{ZONES_FILE}: {e}")
    ok(os.path.exists(ENV_FILE), f"{ENV_FILE} (Telegram)" + ("" if os.path.exists(ENV_FILE) else " missing -> no phone alerts"))
    src_ok = str(VIDEO_SOURCE).isdigit() or str(VIDEO_SOURCE).startswith("rtsp") or os.path.exists(VIDEO_SOURCE)
    ok(src_ok, f"VIDEO_SOURCE {VIDEO_SOURCE}")
    print(f"  videos found: {sorted(glob.glob('videos/*.mp4')) or 'none'}")
