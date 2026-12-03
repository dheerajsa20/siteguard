"""Rule engine (owner: Dheeraj).

Turns raw detections into confirmed violations:
  - PPE:  is there a helmet on the head region / a vest on the torso region?
  - Zone: are the worker's feet inside a danger polygon?
  - Fall: does fall.is_fallen() say this worker fell?
A violation is reported only after it has lasted long enough (persistence), or at
once when the model is very sure it sees a bare head / no vest, and only once per
cooldown period per worker, so alerts do not repeat.
"""
import time
from collections import deque

import config

try:                                   # Shapely is the main zone check
    from shapely.geometry import Point, Polygon
    HAVE_SHAPELY = True
except ImportError:                    # fallback so the project still runs without it
    import numpy as np
    import cv2
    HAVE_SHAPELY = False

try:                                   # fall detection is optional
    import fall as fall_module
except Exception as e:                 # noqa: BLE001
    print(f"[rules] fall detection disabled: {e}")
    fall_module = None

# state, keyed by (track_id, violation_type)
_first_seen = {}    # when the violation started
_last_alert = {}    # when we last reported it
_last_seen_id = {}  # track_id -> last time this worker was seen
_active = {}        # track_id -> what is wrong with this worker in the latest check (for the labels)
_last_hit = {}      # when the violation was last seen (short gaps do not restart its timer)
_strong_run = {}    # checks in a row with a very sure "NO-helmet" / "NO-vest" box
_absent_hist = {}   # (track_id, type) -> deque of (time, helmet/vest NOT seen) for the absence vote
_worn_hist = {}     # (track_id, type) -> deque of (time, helmet/vest clearly seen) over ABSENCE_MEMORY_SEC
_poly_cache = {}    # zone list id -> prepared polygons


# ---------------------------------------------------------------- geometry
def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _intersection(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    return _area((x1, y1, x2, y2))


def _centre(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def head_region(p):
    x1, y1, x2, y2 = p
    h, w = y2 - y1, x2 - x1
    pad = 0.10 * w                     # allow helmets slightly wider than the body box
    return (x1 - pad, y1, x2 + pad, y1 + config.HEAD_FRAC * h)


def torso_region(p):
    x1, y1, x2, y2 = p
    h = y2 - y1
    top, bottom = config.TORSO_FRAC
    return (x1, y1 + top * h, x2, y1 + bottom * h)


def _inside(pt, box):
    return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]


def helmet_conf(person, helmets):
    """Highest confidence of a helmet on this person's head (0 if none)."""
    head = head_region(person)
    return max((h[4] if len(h) > 4 else 1.0 for h in helmets if _inside(_centre(h[:4]), head)), default=0.0)


def vest_conf(person, vests):
    """Highest confidence of a vest covering this person's torso (0 if none)."""
    torso = torso_region(person)
    ta = _area(torso)
    if ta <= 0:
        return 0.0
    return max((v[4] if len(v) > 4 else 1.0 for v in vests
                if _intersection(v[:4], torso) / ta >= config.VEST_MIN_OVERLAP), default=0.0)


def has_helmet(person, helmets):
    return helmet_conf(person, helmets) > 0


def has_vest(person, vests):
    return vest_conf(person, vests) > 0


def flagged(person, boxes):
    """True if a no_helmet / no_vest box sits inside this person's box."""
    return any(_inside(_centre(b[:4]), person) for b in boxes)


def flag_conf(person, boxes):
    """Highest confidence of the no_helmet / no_vest boxes inside this person's box (0 if none)."""
    return max((b[4] if len(b) > 4 else 0.0 for b in boxes if _inside(_centre(b[:4]), person)), default=0.0)


def feet_point(p):
    return ((p[0] + p[2]) / 2, p[3])


def in_any_zone(pt, zones):
    if not zones:
        return False
    key = id(zones)
    if key not in _poly_cache:
        if HAVE_SHAPELY:
            _poly_cache[key] = [Polygon(z) for z in zones if len(z) >= 3]
        else:
            _poly_cache[key] = [np.array(z, dtype=np.int32) for z in zones if len(z) >= 3]
    for poly in _poly_cache[key]:
        if HAVE_SHAPELY:
            if poly.contains(Point(pt)):
                return True
        elif cv2.pointPolygonTest(poly, (float(pt[0]), float(pt[1])), False) > 0:
            return True
    return False


# ---------------------------------------------------------------- raw checks
def ppe_rule(detections):
    """'negative' or 'absence' (see config.PPE_RULE). In 'auto', a model that has "NO-helmet" /
    "NO-vest" classes is trusted to report them, so a helmet it merely misses is not a violation."""
    if config.PPE_RULE in ("negative", "absence"):
        return config.PPE_RULE
    neg = detections.get("neg_classes")
    if neg is None:                    # detections from elsewhere (tests): decide by what is in them
        neg = bool(detections.get("no_helmets") or detections.get("no_vests"))
    return "negative" if neg else "absence"



def current_violations(detections, frame=None, zones=None, now=None):
    """What is wrong in THIS frame, before persistence/cooldown.
    now: the clock check() uses (video time for files), passed on to fall.py.
    Returns {track_id: {"box": box, "types": set_of_types, "strong": types_seen_very_surely}}."""
    helmets = detections.get("helmets", [])
    vests = detections.get("vests", [])
    no_h = detections.get("no_helmets", [])
    no_v = detections.get("no_vests", [])
    ppe_model = bool(helmets or vests or no_h or no_v or detections.get("ppe_model"))
    negative_only = ppe_rule(detections) == "negative"
    out = {}
    for tid, x1, y1, x2, y2 in detections.get("persons", []):
        if tid is None:
            continue
        box = (int(x1), int(y1), int(x2), int(y2))
        types, strong, absent, worn_now = set(), set(), set(), set()
        if ppe_model and (y2 - y1) >= config.MIN_PERSON_HEIGHT:
            for vtype, neg, found, worn in (("no_helmet", no_h, helmets, helmet_conf),
                                            ("no_vest", no_v, vests, vest_conf)):
                sure = flag_conf(box, neg)
                seen = worn(box, found)
                if seen:
                    worn_now.add(vtype)
                if sure > 0 and seen >= sure:
                    sure = 0.0                     # the model is surer the helmet / vest IS there
                if sure > 0 or (not negative_only and seen == 0):
                    types.add(vtype)
                if sure >= config.INSTANT_CONF:
                    strong.add(vtype)
                # any sign of a helmet, even a weak one, means "not absent": a helmet the model is
                # unsure about must never turn into a "no helmet" alarm
                any_sign = seen or (vtype == "no_helmet" and helmet_conf(box, detections.get("helmets_any", [])))
                if (negative_only and vtype in config.ABSENCE_TYPES and not any_sign
                        and (y2 - y1) >= config.ABSENCE_MIN_HEIGHT):
                    absent.add(vtype)              # not seen this time: counts in check()'s vote
        if in_any_zone(feet_point(box), zones):
            types.add("zone")
        if fall_module is not None and frame is not None and config.FALL_ENABLED:
            crop = frame[max(0, box[1]):box[3], max(0, box[0]):box[2]]
            try:
                fallen = crop.size and (fall_module.is_fallen(tid, crop) if now is None
                                        else fall_module.is_fallen(tid, crop, now=now))
                if fallen:
                    types.add("fall")
            except NotImplementedError:
                pass
            except Exception as e:        # noqa: BLE001  never let fall.py crash the loop
                print(f"[rules] fall check error: {e}")
        out[tid] = {"box": box, "types": types, "strong": strong, "absent": absent, "worn": worn_now}
    return out


def _absence_vote(tid, info, now):
    """Models with "NO-helmet" classes only report a bare head, but a head scarf or cloth cap is
    neither a helmet nor a bare head to them, so such a worker was never flagged. Here a worker big
    enough to judge counts as "no helmet" when no helmet was seen on them in at least ABSENCE_RATIO
    of the checks over the last ABSENCE_WINDOW_SEC. A helmet the model misses now and then does not."""
    voted = set()
    for vtype in config.ABSENCE_TYPES:
        key = (tid, vtype)
        worn = _worn_hist.setdefault(key, deque())
        worn.append((now, vtype in info.get("worn", ())))
        while worn and now - worn[0][0] > config.ABSENCE_MEMORY_SEC:
            worn.popleft()
        if sum(w for _, w in worn) >= config.ABSENCE_WEARER_RATIO * len(worn):
            continue      # a helmet wearer: a few seconds without seeing it is the camera, not the worker
                          # (taking it off shows a bare head, which the model reports straight away)
        hist = _absent_hist.setdefault(key, deque())
        hist.append((now, vtype in info.get("absent", ())))
        while hist and now - hist[0][0] > config.ABSENCE_WINDOW_SEC:
            hist.popleft()
        span = now - hist[0][0]
        if (len(hist) >= config.ABSENCE_MIN_SAMPLES and span >= 0.8 * config.ABSENCE_WINDOW_SEC
                and sum(a for _, a in hist) >= config.ABSENCE_RATIO * len(hist)):
            voted.add(vtype)
    return voted


def _gap(vtype):
    """How long a violation may disappear without restarting its timer (detector flicker)."""
    return config.PPE_GAP_SEC if vtype in ("no_helmet", "no_vest") else 0.0


def _needed(vtype):
    if vtype == "zone":
        return config.ZONE_PERSIST_SEC
    if vtype == "fall":
        return 0.0
    return config.PERSIST_SEC


# ---------------------------------------------------------------- contract
def check(detections, frame, zones, now=None):
    """Contract: returns [{'track_id', 'type', 'box'}, ...] for violations that
    lasted long enough and are not in cooldown."""
    now = time.time() if now is None else now
    current = current_violations(detections, frame, zones, now)
    _active.clear()
    alerts = []

    for tid, info in current.items():
        _last_seen_id[tid] = now
        voted = _absence_vote(tid, info, now) - info["types"]
        info["types"] |= voted
        _active[tid] = set(info["types"])
        for vtype in ("no_helmet", "no_vest", "zone", "fall"):
            key = (tid, vtype)
            if vtype not in info["types"]:
                _strong_run.pop(key, None)
                if now - _last_hit.get(key, -1e9) > _gap(vtype):
                    _first_seen.pop(key, None)      # violation stopped: reset its timer
                continue
            _last_hit[key] = now
            start = _first_seen.setdefault(key, now)
            run = _strong_run[key] = _strong_run.get(key, 0) + 1 if vtype in info["strong"] else 0
            # the model is very sure, or the vote already waited ABSENCE_WINDOW_SEC: do not wait again
            sure = run >= config.INSTANT_FRAMES or vtype in voted
            if not sure and now - start < _needed(vtype):
                continue
            if now - _last_alert.get(key, -1e9) < config.COOLDOWN_SEC:
                continue
            _last_alert[key] = now
            alerts.append({"track_id": tid, "type": vtype, "box": info["box"]})

    # forget workers we have not seen for a while
    for tid in [t for t, seen in _last_seen_id.items() if now - seen > config.FORGET_SEC]:
        _last_seen_id.pop(tid, None)
        for d in (_first_seen, _last_alert, _last_hit, _strong_run, _absent_hist, _worn_hist):
            for k in [k for k in d if k[0] == tid]:
                d.pop(k, None)
    return alerts


def active_types():
    """{track_id: types} as the latest check() decided them, the "helmet not seen" vote included,
    so the labels on the video say exactly what the alarms are about."""
    return {tid: set(types) for tid, types in _active.items()}


def zones_changed():
    """Call after loading new zones (forgets the prepared polygons)."""
    _poly_cache.clear()


def reset():
    """Clear all state (used by tests and the self-test)."""
    for d in (_first_seen, _last_alert, _last_seen_id, _last_hit, _strong_run, _absent_hist, _worn_hist,
              _active, _poly_cache):
        d.clear()
    if fall_module is not None and hasattr(fall_module, "reset"):
        fall_module.reset()


if __name__ == "__main__":
    # Self-test: a worker without a helmet for 5 seconds, then walking into a danger zone.
    reset()
    worker = (7, 100, 100, 200, 400)
    vest = (100, 180, 200, 290, 0.9)
    zone = [[90, 380], [400, 380], [400, 450], [90, 450]]
    t = 0.0
    for step in range(50):                     # 10 checks per second
        det = {"persons": [worker], "helmets": [], "vests": [vest], "ppe_model": True}
        for v in check(det, None, [zone] if step >= 30 else [], t):
            print(f"t={t:4.1f}s  ALERT {v['type']:<9} worker {v['track_id']}")
        t += 0.1
    print(f"Expected: no_helmet at about t={config.PERSIST_SEC:.1f} s, zone at about t=3.5 s (0.5 s after entering).")
    print(f"Shapely in use: {HAVE_SHAPELY}, fall detection module: {fall_module is not None}")
