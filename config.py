"""Shared settings for SiteGuard. Every module imports values from here.
Change a value here instead of hard-coding it in your own file."""

# --- Input ---------------------------------------------------------------
VIDEO_SOURCE = "videos/test1.mp4"   # a video file, 0 for webcam, or an rtsp:// URL
CAMERA = "cam1"                     # camera name used in zones.json and the database

# --- Detection (Vedh) ----------------------------------------------------
MODEL_PATH = "models/ppe.pt"        # our trained YOLOv8 model
FALLBACK_MODEL = "yolov8n.pt"       # stock model (persons only) used until ppe.pt exists
CONF = 0.4                          # minimum confidence for a detection
IMGSZ = 480                         # image size given to YOLO (smaller = faster)
FRAME_SKIP = 2                      # process every Nth frame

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
VEST_MIN_OVERLAP = 0.30   # a vest must cover 30% of the torso region

# --- Alerts (Yashwanth) --------------------------------------------------
LANGS = ["kn", "hi"]      # voice alert languages, played in this order
                          # (later: add "ta" for Tamil and "or" for Odia, after recording the clips)
AUDIO_DIR = "audio"       # siren.wav and {helmet,vest,zone,fall}_{lang}.wav
SOUND_ENABLED = True      # False = no sound at all (e.g. in a quiet room)
TELEGRAM_TYPES = ["zone", "fall"]   # only these send a phone alert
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
LIVE_FRAME = "snapshots/latest.jpg"   # main.py saves the current frame here every second

# --- Dashboard (Shashank) -------------------------------------------------
SITE_NAME = "Demo Construction Site, Bengaluru"   # shown under the dashboard title
SCORE_PENALTY = {"no_vest": 2, "no_helmet": 3, "zone": 5, "fall": 10}
SCORE_GOOD = 80           # safety score colours: green from here up,
SCORE_WARN = 50           # orange from here up, red below
LIVE_STALE_SEC = 120      # warn if the live view has not changed for this long
REFRESH_SEC = 5           # default dashboard refresh interval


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
