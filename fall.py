"""Fall detection (owner: Shantanu).

is_fallen(track_id, person_crop) -> bool   (the shared contract)

How it works
  1. MediaPipe Pose finds the shoulders, hips and knees in the worker's crop.
     body_angle() gives the angle of the back (shoulder-midpoint -> hip-midpoint)
     from vertical, 0 = standing, 90 = lying; leg_angle() the same for the thighs
     (hip-midpoint -> knee-midpoint). The worker counts as lying only when BOTH are
     tilted (lying_angle() = the smaller one): a worker bending over to shovel or
     tie rebar has a horizontal back but upright legs, and is not a fall.
  2. Backup signal: the crop's width / height (a standing person is tall and
     thin, a lying person is wide), and the box must also get much shorter than
     when the worker stood (FALL_HEIGHT_RATIO), so a box that only jumps wide
     (worker partly hidden) is no fall. It is ignored while the pose says upright.
  3. FallTracker keeps the last 3 seconds of (time, angle, aspect) per worker.
     FALLEN = the angle went from under 30 to over 60 degrees within about 1 s
     and stayed over 60 for at least 1 more second (or the same for the
     aspect ratio: under 0.8 to over 1.2). Lying down slowly, bending for a
     moment or walking does not count. All thresholds are in config.py.

MediaPipe is optional:
  - MediaPipe 0.10.x (Python 3.11/3.12): the classic mp.solutions.pose API.
  - MediaPipe 1.x (Python 3.13): the new "tasks" API, which needs the model
    file models/pose_landmarker_lite.task  (python fall.py --download-model).
  - Not installed / not working: only the aspect-ratio signal is used.

Self-test:  python fall.py            (synthetic fall / lie-down / walk sequences)
            python fall.py --image photo.jpg   (body angle of the person in a photo)
"""
import math
import os
import time
from collections import deque

import config

# MediaPipe landmark numbers
L_SHOULDER, R_SHOULDER, L_HIP, R_HIP = 11, 12, 23, 24
L_KNEE, R_KNEE = 25, 26
MIN_VISIBILITY = 0.5


# ------------------------------------------------------------------ pure maths
def body_angle(landmarks):
    """Angle of the shoulder-midpoint -> hip-midpoint line from vertical, in degrees.
    landmarks: MediaPipe's 33 points as (x, y) pairs in PIXELS (or objects with .x .y).
    Returns 0 for a standing body, 90 for a lying body, None if it cannot be computed."""
    def xy(p):
        return (p.x, p.y) if hasattr(p, "x") else (p[0], p[1])
    ls, rs, lh, rh = (xy(landmarks[i]) for i in (L_SHOULDER, R_SHOULDER, L_HIP, R_HIP))
    sx, sy = (ls[0] + rs[0]) / 2, (ls[1] + rs[1]) / 2
    hx, hy = (lh[0] + rh[0]) / 2, (lh[1] + rh[1]) / 2
    dx, dy = hx - sx, hy - sy
    if dx == 0 and dy == 0:
        return None
    return math.degrees(math.atan2(abs(dx), abs(dy)))


def leg_angle(landmarks):
    """Angle of the hip-midpoint -> knee-midpoint line (the thighs) from vertical, in degrees."""
    def xy(p):
        return (p.x, p.y) if hasattr(p, "x") else (p[0], p[1])
    lh, rh, lk, rk = (xy(landmarks[i]) for i in (L_HIP, R_HIP, L_KNEE, R_KNEE))
    dx = (lk[0] + rk[0]) / 2 - (lh[0] + rh[0]) / 2
    dy = (lk[1] + rk[1]) / 2 - (lh[1] + rh[1]) / 2
    if dx == 0 and dy == 0:
        return None
    return math.degrees(math.atan2(abs(dx), abs(dy)))


def lying_angle(landmarks, legs_visible=True):
    """How much the whole body lies down: the smaller of the back and thigh angles.
    Without visible legs (and FALL_NEED_LEGS) there is no decision: None."""
    back = body_angle(landmarks)
    if back is None or not config.FALL_NEED_LEGS:
        return back
    if not legs_visible:
        return None
    legs = leg_angle(landmarks)
    return None if legs is None else min(back, legs)


class FallTracker:
    """Remembers recent (time, angle, aspect) samples per worker and decides 'fallen'."""

    def __init__(self):
        self.history = {}      # track_id -> deque of (t, angle or None, aspect or None)
        self.last_seen = {}    # track_id -> time

    def update(self, track_id, t, angle, aspect, height=None):
        """Add one sample and return True if this worker has fallen.
        height: the box height in pixels (for the 'box got much shorter' check), or None."""
        h = self.history.setdefault(track_id, deque())
        h.append((t, angle, aspect, height))
        while h and t - h[0][0] > config.FALL_WINDOW_SEC:
            h.popleft()
        self.last_seen[track_id] = t
        self.forget_old(t)
        angles = [(s[0], s[1]) for s in h if s[1] is not None]
        if self.sudden_and_held(angles, t, config.FALL_ANGLE_UPRIGHT, config.FALL_ANGLE_FALLEN):
            return True
        # backup signal: the box shape, unless the pose saw this worker upright just now
        recent = [a for (ts, a) in angles if t - ts <= 0.5]
        if recent and recent[-1] <= config.FALL_ANGLE_FALLEN:
            return False
        aspects = [(s[0], s[2]) for s in h if s[2] is not None]
        if not self.sudden_and_held(aspects, t, config.FALL_ASPECT_UPRIGHT, config.FALL_ASPECT_FALLEN):
            return False
        if height is None:
            return True
        upright = [s[3] for s in h if s[3] and s[2] is not None and s[2] < config.FALL_ASPECT_UPRIGHT]
        return bool(upright) and height <= config.FALL_HEIGHT_RATIO * max(upright)

    @staticmethod
    def sudden_and_held(samples, now, low, high):
        """samples: [(t, value)] oldest first. True if the value went from < low to > high
        within FALL_DROP_SEC and has stayed > high for at least FALL_HOLD_SEC until now."""
        if not samples or samples[-1][1] <= high:
            return False
        # find where the current "down" run started (all samples after it are > high)
        i = len(samples) - 1
        while i > 0 and samples[i - 1][1] > high:
            i -= 1
        down_since = samples[i][0]
        if now - down_since < config.FALL_HOLD_SEC:
            return False                              # not down long enough yet
        # the last upright sample before the run
        for t, v in reversed(samples[:i]):
            if v < low:
                return down_since - t <= config.FALL_DROP_SEC
        return False                                  # never saw this worker upright

    def forget_old(self, now):
        for tid in [k for k, seen in self.last_seen.items() if now - seen > config.FALL_FORGET_SEC]:
            self.last_seen.pop(tid, None)
            self.history.pop(tid, None)


# ------------------------------------------------------------------ MediaPipe
_tracker = FallTracker()
_pose = None            # the one pose model instance
_backend = None         # None = not tried yet, "solutions", "tasks" or False (aspect ratio only)


def _load_pose():
    """Create the MediaPipe pose model once. Sets _backend."""
    global _pose, _backend
    if _backend is not None:
        return _backend
    os.environ.setdefault("GLOG_minloglevel", "2")        # hide MediaPipe's C++ log spam
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
    try:
        import mediapipe as mp
    except Exception as e:  # noqa: BLE001
        print(f"[fall] MediaPipe not available ({e}): using the box aspect ratio only. "
              f"See README 'Fall detection' to enable pose.")
        _backend = False
        return _backend
    try:
        if hasattr(mp, "solutions"):                      # MediaPipe 0.10.x
            _pose = mp.solutions.pose.Pose(static_image_mode=True, model_complexity=0)
            _backend = "solutions"
        else:                                             # MediaPipe 1.x
            if not os.path.exists(config.POSE_MODEL):
                raise FileNotFoundError(f"{config.POSE_MODEL} missing (run: python fall.py --download-model)")
            from mediapipe.tasks.python import BaseOptions, vision
            opts = vision.PoseLandmarkerOptions(base_options=BaseOptions(model_asset_path=config.POSE_MODEL),
                                                running_mode=vision.RunningMode.IMAGE, num_poses=1)
            _pose = vision.PoseLandmarker.create_from_options(opts)
            import atexit
            atexit.register(_close_pose)
            _backend = "tasks"
        print(f"[fall] MediaPipe {getattr(mp, '__version__', '?')} pose ready ({_backend} API)")
    except Exception as e:  # noqa: BLE001
        print(f"[fall] MediaPipe pose could not start ({e}): using the box aspect ratio only.")
        _pose, _backend = None, False
    return _backend


def _close_pose():
    """Close MediaPipe 1.x at exit. Its own clean-up can fail when Python is already
    shutting down, which prints a scary (but harmless) error, so we hide that."""
    try:
        _pose.close()
    except Exception:  # noqa: BLE001
        pass
    finally:
        _pose._handle = None          # so MediaPipe does not try to close it again


def pose_angle(person_crop):
    """Body angle of the person in a BGR crop, or None (too small, no pose found, no MediaPipe)."""
    h, w = person_crop.shape[:2]
    if h < config.FALL_MIN_CROP_H or not _load_pose():
        return None
    import cv2
    rgb = cv2.cvtColor(person_crop, cv2.COLOR_BGR2RGB)
    if _backend == "solutions":
        res = _pose.process(rgb)
        points = res.pose_landmarks.landmark if res.pose_landmarks else None
    else:
        import mediapipe as mp
        res = _pose.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb.copy()))
        points = res.pose_landmarks[0] if res.pose_landmarks else None
    if points is None:
        return None
    if any(getattr(points[i], "visibility", 1.0) < MIN_VISIBILITY for i in (L_SHOULDER, R_SHOULDER, L_HIP, R_HIP)):
        return None                                       # shoulders/hips hidden: do not guess
    legs = all(getattr(points[i], "visibility", 1.0) >= MIN_VISIBILITY for i in (L_KNEE, R_KNEE))
    pixels = [(p.x * w, p.y * h) for p in points]         # MediaPipe gives 0-1; angles need pixels
    return lying_angle(pixels, legs)


# ------------------------------------------------------------------ the contract
def is_fallen(track_id, person_crop, now=None):
    """Contract: True if worker `track_id` has fallen, given a BGR crop of that worker.
    now: time in seconds (rules.py passes the video clock); default is the real clock."""
    now = time.time() if now is None else now
    h, w = person_crop.shape[:2]
    if h == 0 or w == 0:
        return False
    try:
        angle = pose_angle(person_crop)
    except Exception as e:  # noqa: BLE001  never let MediaPipe stop the video loop
        print(f"[fall] pose error: {e}")
        angle = None
    return _tracker.update(track_id, now, angle, w / h, h)


def reset():
    """Forget all workers (used by tests)."""
    global _tracker
    _tracker = FallTracker()


def download_model():
    """Download the MediaPipe 1.x pose model (needs internet once)."""
    import urllib.request
    if os.path.exists(config.POSE_MODEL):
        print(f"{config.POSE_MODEL} already there")
        return
    os.makedirs(os.path.dirname(config.POSE_MODEL) or ".", exist_ok=True)
    print(f"Downloading {config.POSE_MODEL_URL}\n -> {config.POSE_MODEL}")
    urllib.request.urlretrieve(config.POSE_MODEL_URL, config.POSE_MODEL)
    print(f"Done ({os.path.getsize(config.POSE_MODEL) / 1e6:.1f} MB)")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Fall detection self-test")
    ap.add_argument("--image", help="photo of one person: print the body angle")
    ap.add_argument("--download-model", action="store_true", help="download the MediaPipe 1.x pose model")
    a = ap.parse_args()

    if a.download_model:
        download_model()
    print("Pose backend:", _load_pose() or "none (aspect ratio only)")

    def run(name, angles, aspects, dt=0.1):
        tr = FallTracker()
        hits = [round(i * dt, 1) for i, (ang, asp) in enumerate(zip(angles, aspects))
                if tr.update(1, i * dt, ang, asp)]
        print(f"  {name:<28} fallen: {'YES at t=' + str(hits[0]) + ' s' if hits else 'no'}")

    print("Synthetic sequences (10 samples per second):")
    fall_angles = [5] * 20 + [5 + 20 * k for k in range(1, 5)] + [85] * 20
    run("sudden fall (pose)", fall_angles, [None] * len(fall_angles))
    slow = [5 + 2 * k for k in range(40)] + [85] * 30
    run("lying down slowly (pose)", slow, [None] * len(slow))
    walk = [10 + 8 * math.sin(k) for k in range(60)]
    run("walking (pose + aspect)", walk, [0.4 + 0.05 * math.sin(k) for k in range(60)])
    asp = [0.4] * 20 + [0.9, 1.5, 2.2, 2.7] + [2.7] * 20
    run("sudden fall (aspect only)", [None] * len(asp), asp)

    if a.image:
        import cv2
        img = cv2.imread(a.image)
        if img is None:
            raise SystemExit(f"Could not read {a.image}")
        ang = pose_angle(img)
        print(f"Body angle in {a.image}: {'no pose found' if ang is None else f'{ang:.0f} degrees'}")
