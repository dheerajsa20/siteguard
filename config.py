"""Shared settings for SiteGuard. Every module imports values from here.
Change a value here instead of hard-coding it in your own file."""

# --- Input ---------------------------------------------------------------
VIDEO_SOURCE = "videos/test1.mp4"   # a video file, 0 for webcam, or an rtsp:// URL
CAMERA = "cam1"                     # camera name used in zones.json and the database

# --- Detection (Vedh) ----------------------------------------------------
MODEL_PATH = "models/ppe.pt"        # our trained YOLOv8 model
FALLBACK_MODEL = "yolov8n.pt"       # stock model (persons only) used until ppe.pt exists
CONF = 0.4                          # minimum confidence for a helmet / vest detection
NO_PPE_CONF = 0.6                   # minimum confidence for a "NO-helmet" / "NO-vest" detection
PPE_CROP_PASS = True                # second look: run the model again on a zoomed-in crop of each worker
                                    # (far-away heads are too small on the whole frame); False = faster
CROP_IMGSZ = 320                    # each worker's crop is enlarged to this size
CROP_NO_PPE_CONF = 0.4              # "NO-helmet" / "NO-vest" in a crop counts from this confidence
CROP_MAX_PEOPLE = 8                 # at most this many workers get a second look per frame (biggest first)
                                    # (stricter: a wrong one raises a false alarm)
TRACKER = "siteguard_botsort.yaml"  # BoT-SORT + re-identification: a worker keeps the same ID
                                    # even after being lost for a while. Faster but less steady:
                                    # "siteguard_tracker.yaml" (ByteTrack)
TRACK_CONF = 0.1                    # weak person boxes still go to the tracker so IDs do not change
IMGSZ = 480                         # image size given to YOLO (smaller = faster)
USE_MPS = True                      # Apple Silicon Mac: run YOLO on its GPU (False = CPU only)
SHOW_ALL_CLASSES = True             # also draw the model's other classes (mask, cone, machinery...)
FRAME_SKIP = 2                      # process every Nth frame

# Our dataset's class names -> the contract's keys (case-insensitive).
# Add names here if Vedh's dataset uses different ones.
CLASS_MAP = {
    "person": "persons", "worker": "persons",
    "helmet": "helmets", "hardhat": "helmets", "hard-hat": "helmets",
    "vest": "vests", "safety vest": "vests", "safety-vest": "vests",
    "no-hardhat": "no_helmets", "no-helmet": "no_helmets", "head": "no_helmets",
    "no-safety vest": "no_vests", "no-vest": "no_vests",
    # names used by the Roboflow construction-safety style datasets (e.g. "Construction-Hat")
    "construction-hat": "helmets", "safety-helmet": "helmets",
    "no-construction-hat": "no_helmets", "no-safety-helmet": "no_helmets",
    "no-safety-vest": "no_vests",
}

# --- Rules (Dheeraj) -----------------------------------------------------
PERSIST_SEC = 1.0         # a missing helmet / vest must be seen this long before an alert
PPE_GAP_SEC = 0.7         # ...but the detector may lose it for this long without restarting that timer
INSTANT_CONF = 0.75       # a "NO-helmet" / "NO-vest" box at least this sure alerts at once (no waiting)...
INSTANT_FRAMES = 2        # ...once it is seen in this many checks in a row (one odd frame is not enough)
ABSENCE_TYPES = ["no_helmet"]   # also flag these when the helmet is simply NOT SEEN (head scarf, cloth cap):
ABSENCE_WINDOW_SEC = 2.5  # ...over this many seconds (the alarm comes after about 2 s)
ABSENCE_RATIO = 0.8       # ...in at least this share of the checks
ABSENCE_MIN_SAMPLES = 5   # ...with at least this many checks
ABSENCE_MIN_HEIGHT = 120  # ...on workers at least this tall (pixels): too small = cannot judge. [] = off
ABSENCE_SEEN_CONF = 0.2   # a helmet found with at least this confidence means "not absent" (weak signs count)
ABSENCE_MEMORY_SEC = 30.0 # a worker whose helmet was clearly seen in ABSENCE_WEARER_RATIO of the checks over
ABSENCE_WEARER_RATIO = 0.2  # this time is a helmet wearer: only a seen bare head flags them, not a missed helmet
ZONE_PERSIST_SEC = 0.5    # danger-zone entry must last this long
COOLDOWN_SEC = 60.0       # do not alert the same worker for the same thing again within this time
ALERT_SHOW_SEC = 5.0      # keep an alert's label (e.g. FALL) on the video for this long
FORGET_SEC = 10.0         # forget a worker ID not seen for this long
MIN_PERSON_HEIGHT = 60    # ignore people smaller than this (pixels): too far to judge PPE
HEAD_FRAC = 0.25          # top 25% of the person box is the head region
TORSO_FRAC = (0.25, 0.65) # 25%-65% of the box height is the torso region
VEST_MIN_OVERLAP = 0.30   # a vest must cover 30% of the torso region
PPE_RULE = "auto"         # how "no helmet" / "no vest" is decided:
                          #  "negative": only when the model SEES a bare head / no vest on the worker
                          #              ("NO-Hardhat", "NO-Safety Vest" classes). Few false alarms:
                          #              a helmet the model misses (worker bent over, hidden by
                          #              rebar) is not a violation.
                          #  "absence":  also when no helmet / vest box is found on the worker.
                          #              Needed for a model without "NO-..." classes.
                          #  "auto":     "negative" if the model has "NO-..." classes, else "absence"

# --- Alerts (Yashwanth) --------------------------------------------------
LANGS = ["kn", "hi"]      # voice alert languages, played in this order
                          # (later: add "ta" for Tamil and "or" for Odia, after recording the clips)
AUDIO_DIR = "audio"       # siren.wav and {helmet,vest,zone,fall}_{lang}.wav
SOUND_ENABLED = True      # False = no sound at all (e.g. in a quiet room)
ALARM_REPEAT = 3          # play the siren + voice messages this many times per alarm (workers must not miss it)
ALARM_REPEAT_PAUSE = 0.5  # seconds of silence between the repeats
ALARM_GATHER_SEC = 0.6    # wait this long before an alarm, so violations found together are named in one alarm
ALARM_GAP_SEC = 20.0      # after an alarm sound, stay quiet this long (new alerts are still saved
                          # and shown, just not sounded), so the speaker never beeps non-stop
VIOLATION_TYPES = ["no_helmet", "no_vest", "zone", "fall"]
TELEGRAM_TYPES = ["no_helmet", "no_vest", "zone", "fall"]   # these send a photo to the phone
                                    # (each worker at most once per COOLDOWN_SEC for the same thing)
TELEGRAM_ENABLED = True   # False = never send to Telegram (the token in .env is kept)
ENV_FILE = ".env"         # holds TELEGRAM_TOKEN and TELEGRAM_CHAT_ID (never commit it)
TELEGRAM_TIMEOUT = 10     # seconds to wait for Telegram before giving up
TELEGRAM_RETRY_SEC = 60   # retry failed Telegram sends this often
TELEGRAM_RETRY_MAX = 20   # keep at most this many failed sends (oldest dropped)

# --- Fall detection (Shantanu) -------------------------------------------
FALL_ENABLED = True       # False = no fall alarms at all (e.g. a camera angle where it misfires)
FALL_NEED_LEGS = True     # pose: a fall also needs the LEGS to be horizontal (hip -> knee). A worker
                          # bending over (shovelling, tying rebar) has a horizontal back but upright
                          # legs, and is not a fall. Hidden legs = no decision from the pose.
FALL_ANGLE_UPRIGHT = 30   # body angle from vertical (degrees) below this = upright
FALL_ANGLE_FALLEN = 60    # above this = lying
FALL_ASPECT_UPRIGHT = 0.8 # backup signal: box width/height below this = upright
FALL_ASPECT_FALLEN = 1.5  # above this = lying
FALL_HEIGHT_RATIO = 0.6   # backup signal: the box must also shrink to 60% of its upright height
                          # (a box that just jumps wide, e.g. partly hidden behind rebar, is no fall)
FALL_DROP_SEC = 1.0       # upright -> lying must happen within this time (a fall is fast)
FALL_HOLD_SEC = 1.5       # ...and the worker must stay down at least this long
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
DRAW_STYLE = "labels"     # "labels": every box with its class name and confidence ("0.94 Construction-Hat"),
                          #           missing PPE in red, people in blue, and "Attention!" on a violation
                          # "ids":    people with their tracking ID ("ID 3: no helmet")
SHOW_IDS = False          # "labels" style: also show each worker's tracking ID
LIVE_FPS = 15             # at most this many live frames a second for the web console (smooth video)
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
    "INSTANT_CONF": (float, 0.5, 1.0),         # 1.0 = never alert at once
    "ZONE_PERSIST_SEC": (float, 0.0, 10.0),
    "COOLDOWN_SEC": (float, 5.0, 3600.0),
    "ALARM_REPEAT": (float, 1.0, 5.0),        # whole numbers only (the Settings field steps by 1)
    "ALARM_GAP_SEC": (float, 0.0, 600.0),
    "CONF": (float, 0.1, 0.95),
    "LANGS": (list, 1, len(LANG_NAMES)),      # 1 to 4 language codes, in playing order
    "TELEGRAM_ENABLED": (bool, None, None),
    "FALL_ENABLED": (bool, None, None),
    "TELEGRAM_TYPES": ("types", 0, len(VIOLATION_TYPES)),   # which violations go to the phone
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
        elif kind == "types":
            if (not isinstance(value, list) or any(v not in VIOLATION_TYPES for v in value)
                    or len(set(value)) != len(value)):
                errors[name] = f"choose from {', '.join(VIOLATION_TYPES)}"
            else:
                clean[name] = [t for t in VIOLATION_TYPES if t in value]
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
    ok(os.path.exists(FALLBACK_MODEL), f"fallback model {FALLBACK_MODEL}"
       + ("" if os.path.exists(FALLBACK_MODEL) else " missing -> downloaded on first run (needs internet)"))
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
